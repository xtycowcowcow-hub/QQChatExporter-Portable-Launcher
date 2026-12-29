using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Text;
using System.Threading;
using System.Windows.Forms;

internal sealed class RestoreForm : Form
{
    private readonly string root;
    private readonly TextBox jsonBox;
    private readonly TextBox outputBox;
    private readonly CheckBox compressBox;
    private readonly Button generateButton;
    private readonly Button openResultButton;
    private readonly Label statusLabel;
    private readonly ProgressBar progressBar;
    private readonly TextBox logBox;
    private Process currentProcess;
    private string generatedHtml;

    public RestoreForm(string root)
    {
        this.root = root;
        Text = "QQ 聊天记录还原";
        StartPosition = FormStartPosition.CenterParent;
        FormBorderStyle = FormBorderStyle.FixedSingle;
        MaximizeBox = false;
        ClientSize = new Size(720, 560);
        Font = new Font("Microsoft YaHei UI", 9F);

        var title = new Label();
        title.Text = "把导出的 JSON 还原成 QQ 风格网页";
        title.Font = new Font("Microsoft YaHei UI", 14F, FontStyle.Bold);
        title.AutoSize = true;
        title.Location = new Point(20, 16);
        Controls.Add(title);

        var description = new Label();
        description.Text = "保留文字、图片、头像、表情和引用回复；生成后可搜索聊天内容。请选择 QCE 导出的 JSON 文件。";
        description.Location = new Point(22, 55);
        description.Size = new Size(675, 40);
        Controls.Add(description);

        Controls.Add(MakeLabel("聊天记录 JSON", 22, 104, 90));
        jsonBox = MakeTextBox(116, 99, 474);
        Controls.Add(jsonBox);
        Controls.Add(MakeButton("选择文件…", 604, 96, 96, BrowseJson_Click));

        Controls.Add(MakeLabel("输出目录", 22, 148, 90));
        outputBox = MakeTextBox(116, 143, 474);
        Controls.Add(outputBox);
        Controls.Add(MakeButton("选择文件夹…", 604, 140, 96, BrowseOutput_Click));

        compressBox = new CheckBox();
        compressBox.Text = "压缩大图并转换为 WebP（推荐；小贴纸和动图保持原样）";
        compressBox.Checked = true;
        compressBox.AutoSize = true;
        compressBox.Location = new Point(116, 184);
        Controls.Add(compressBox);

        generateButton = MakeButton("生成聊天记录", 22, 222, 150, Generate_Click);
        generateButton.Font = new Font("Microsoft YaHei UI", 9F, FontStyle.Bold);
        generateButton.Size = new Size(150, 40);
        Controls.Add(generateButton);

        openResultButton = MakeButton("打开生成页面", 184, 222, 150, OpenResult_Click);
        openResultButton.Size = new Size(150, 40);
        openResultButton.Enabled = false;
        Controls.Add(openResultButton);

        var closeButton = MakeButton("关闭", 604, 222, 96, delegate { Close(); });
        closeButton.Size = new Size(96, 40);
        Controls.Add(closeButton);

        statusLabel = new Label();
        statusLabel.Text = "请选择导出的 JSON 文件。";
        statusLabel.Location = new Point(22, 276);
        statusLabel.Size = new Size(678, 23);
        Controls.Add(statusLabel);

        progressBar = new ProgressBar();
        progressBar.Location = new Point(22, 303);
        progressBar.Size = new Size(678, 8);
        Controls.Add(progressBar);

        logBox = new TextBox();
        logBox.Multiline = true;
        logBox.ReadOnly = true;
        logBox.ScrollBars = ScrollBars.Vertical;
        logBox.BackColor = Color.White;
        logBox.Location = new Point(22, 324);
        logBox.Size = new Size(678, 214);
        Controls.Add(logBox);

        FormClosing += RestoreForm_FormClosing;
    }

    private static Label MakeLabel(string text, int x, int y, int width)
    {
        return new Label { Text = text, Location = new Point(x, y), Size = new Size(width, 26) };
    }

    private static TextBox MakeTextBox(int x, int y, int width)
    {
        return new TextBox { Location = new Point(x, y), Size = new Size(width, 28) };
    }

    private static Button MakeButton(string text, int x, int y, int width, EventHandler onClick)
    {
        var button = new Button { Text = text, Location = new Point(x, y), Size = new Size(width, 32) };
        button.Click += onClick;
        return button;
    }

    private void BrowseJson_Click(object sender, EventArgs e)
    {
        using (var dialog = new OpenFileDialog())
        {
            dialog.Title = "选择 QQChatExporter 导出的 JSON";
            dialog.Filter = "QQChatExporter 导出文件 (*.json)|*.json|所有文件 (*.*)|*.*";
            string exports = Path.Combine(root, "exports");
            if (Directory.Exists(exports)) dialog.InitialDirectory = exports;
            if (dialog.ShowDialog(this) != DialogResult.OK) return;
            jsonBox.Text = dialog.FileName;
            outputBox.Text = Path.GetDirectoryName(dialog.FileName);
            statusLabel.Text = "已选择文件，点击“生成聊天记录”。";
            openResultButton.Enabled = false;
        }
    }

    private void BrowseOutput_Click(object sender, EventArgs e)
    {
        using (var dialog = new FolderBrowserDialog())
        {
            dialog.Description = "选择聊天记录网页和素材的保存目录";
            if (Directory.Exists(outputBox.Text)) dialog.SelectedPath = outputBox.Text;
            if (dialog.ShowDialog(this) == DialogResult.OK) outputBox.Text = dialog.SelectedPath;
        }
    }

    private void Generate_Click(object sender, EventArgs e)
    {
        if (currentProcess != null) return;
        string input = jsonBox.Text.Trim().Trim('"');
        string output = outputBox.Text.Trim().Trim('"');
        if (!File.Exists(input))
        {
            MessageBox.Show(this, "请先选择有效的 JSON 文件。", "聊天记录还原", MessageBoxButtons.OK, MessageBoxIcon.Information);
            return;
        }
        if (String.IsNullOrWhiteSpace(output)) output = Path.GetDirectoryName(input);
        outputBox.Text = output;

        string python = Path.Combine(root, "restore", "runtime", "python.exe");
        string script = Path.Combine(root, "restore", "qqchat_restore.py");
        if (!File.Exists(python) || !File.Exists(script))
        {
            MessageBox.Show(this, "还原运行库不完整。请重新运行首次组装脚本，不要只复制启动器 EXE。", "无法启动还原", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return;
        }

        Directory.CreateDirectory(Path.Combine(root, "logs"));
        string resultFile = Path.Combine(root, "logs", "restore-" + Guid.NewGuid().ToString("N") + ".result");
        string arguments = Quote(script) + " " + Quote(input) + " -o " + Quote(output)
            + " --no-open --result-file " + Quote(resultFile);
        if (!compressBox.Checked) arguments += " --no-compress";

        var start = new ProcessStartInfo();
        start.FileName = python;
        start.Arguments = arguments;
        start.WorkingDirectory = Path.Combine(root, "restore");
        start.UseShellExecute = false;
        start.CreateNoWindow = true;
        start.RedirectStandardOutput = true;
        start.RedirectStandardError = true;
        start.StandardOutputEncoding = Encoding.UTF8;
        start.StandardErrorEncoding = Encoding.UTF8;
        start.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";
        start.EnvironmentVariables["PYTHONUTF8"] = "1";

        var process = new Process();
        process.StartInfo = start;
        process.OutputDataReceived += delegate(object s, DataReceivedEventArgs args) { AppendLog(args.Data); };
        process.ErrorDataReceived += delegate(object s, DataReceivedEventArgs args) { AppendLog(args.Data); };

        try
        {
            process.Start();
            currentProcess = process;
            process.BeginOutputReadLine();
            process.BeginErrorReadLine();
        }
        catch (Exception error)
        {
            process.Dispose();
            MessageBox.Show(this, error.Message, "无法启动还原", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return;
        }

        generatedHtml = null;
        openResultButton.Enabled = false;
        generateButton.Enabled = false;
        progressBar.Style = ProgressBarStyle.Marquee;
        progressBar.MarqueeAnimationSpeed = 25;
        statusLabel.Text = "正在生成，请稍候；大型记录可能需要几分钟。";
        logBox.Clear();
        AppendLog("开始处理：" + input);

        var worker = new Thread(delegate()
        {
            int exitCode;
            try
            {
                process.WaitForExit();
                exitCode = process.ExitCode;
            }
            catch
            {
                exitCode = -1;
            }
            string result = "";
            try
            {
                if (File.Exists(resultFile)) result = File.ReadAllText(resultFile, Encoding.UTF8).Trim();
                File.Delete(resultFile);
            }
            catch { }
            try
            {
                BeginInvoke(new Action(delegate { FinishRestore(process, exitCode, result); }));
            }
            catch { }
        });
        worker.IsBackground = true;
        worker.Start();
    }

    private void FinishRestore(Process process, int exitCode, string result)
    {
        progressBar.Style = ProgressBarStyle.Blocks;
        generateButton.Enabled = true;
        if (currentProcess == process) currentProcess = null;
        process.Dispose();

        if (exitCode == 0 && !String.IsNullOrWhiteSpace(result) && File.Exists(result))
        {
            generatedHtml = result;
            openResultButton.Enabled = true;
            statusLabel.Text = "生成完成。网页与 assets 素材目录需一起保留。";
            AppendLog("已生成：" + result);
            return;
        }
        statusLabel.Text = "生成失败，请查看下方日志。";
        AppendLog("还原进程退出，代码：" + exitCode);
    }

    private void OpenResult_Click(object sender, EventArgs e)
    {
        if (String.IsNullOrWhiteSpace(generatedHtml) || !File.Exists(generatedHtml)) return;
        try
        {
            Process.Start(new ProcessStartInfo(generatedHtml) { UseShellExecute = true });
        }
        catch (Exception error)
        {
            MessageBox.Show(this, error.Message, "无法打开网页", MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
    }

    private void AppendLog(string text)
    {
        if (String.IsNullOrEmpty(text) || IsDisposed) return;
        try
        {
            if (InvokeRequired)
            {
                BeginInvoke(new Action(delegate { AppendLog(text); }));
                return;
            }
            logBox.AppendText(text + Environment.NewLine);
        }
        catch { }
    }

    private void RestoreForm_FormClosing(object sender, FormClosingEventArgs e)
    {
        var process = currentProcess;
        currentProcess = null;
        if (process == null) return;
        try
        {
            if (!process.HasExited) process.Kill();
            process.WaitForExit(2000);
        }
        catch { }
    }

    private static string Quote(string value)
    {
        return "\"" + value.Replace("\"", "") + "\"";
    }
}
