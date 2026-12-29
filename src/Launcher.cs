using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Net.Sockets;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;

internal static class PortableLauncher
{
    private const int ApiPort = 40653;
    private const int WebUiPort = 6099;

    [STAThread]
    private static void Main()
    {
        string root = Path.GetFullPath(AppDomain.CurrentDomain.BaseDirectory);
#if STOP_MODE
        StopPortableProcesses(root, true);
#else
        bool ownsMutex;
        using (var singleInstance = new Mutex(true, "Local\\QQChatExporterPortableLauncher", out ownsMutex))
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new LauncherControlForm(root, ownsMutex));
        }
#endif
    }

    private static void StartApplication(string root)
    {
        Directory.CreateDirectory(Path.Combine(root, "exports"));
        Directory.CreateDirectory(Path.Combine(root, "scheduled-exports"));
        Directory.CreateDirectory(Path.Combine(root, "logs"));
        Directory.CreateDirectory(Path.Combine(root, "data", "qq"));
        Directory.CreateDirectory(UserDataDir(root));
        WritePortableConfig(root);
        string webToken = WriteNapCatConfig(root);

        if (IsPortOpen(ApiPort))
        {
            OpenExporter(root);
            return;
        }
        if (!IsPortOpen(WebUiPort)) StartNode(root);

        DateTime serviceDeadline = DateTime.UtcNow.AddSeconds(60);
        while (DateTime.UtcNow < serviceDeadline)
        {
            if (IsPortOpen(ApiPort))
            {
                OpenExporter(root);
                return;
            }
            if (IsPortOpen(WebUiPort)) break;
            Thread.Sleep(1000);
        }
        if (!IsPortOpen(WebUiPort) && !IsPortOpen(ApiPort))
        {
            throw new TimeoutException("本地服务在 60 秒内没有就绪。可查看程序目录 logs 和 napcat 下的日志。");
        }

        // 已登录时 QCE 会直接就绪；首次使用则先打开 NapCat 的账号登录页。
        DateTime quickLoginDeadline = DateTime.UtcNow.AddSeconds(12);
        while (DateTime.UtcNow < quickLoginDeadline && !IsPortOpen(ApiPort)) Thread.Sleep(1000);
        if (IsPortOpen(ApiPort))
        {
            OpenExporter(root);
            return;
        }

        OpenUrl("http://localhost:" + WebUiPort + "/webui/web_login?token=" + Uri.EscapeDataString(webToken));
        DateTime loginDeadline = DateTime.UtcNow.AddMinutes(20);
        while (DateTime.UtcNow < loginDeadline)
        {
            if (IsPortOpen(ApiPort))
            {
                OpenExporter(root);
                return;
            }
            Thread.Sleep(2000);
        }
    }

    private static string UserDataDir(string root)
    {
        return Path.Combine(root, "userdata", ".qq-chat-exporter");
    }

    private static Dictionary<string, object> ReadJsonObject(string path)
    {
        if (!File.Exists(path)) return new Dictionary<string, object>();
        try
        {
            var value = new JavaScriptSerializer().Deserialize<Dictionary<string, object>>(File.ReadAllText(path, Encoding.UTF8));
            return value ?? new Dictionary<string, object>();
        }
        catch
        {
            return new Dictionary<string, object>();
        }
    }

    private static void WriteJsonObject(string path, Dictionary<string, object> value)
    {
        File.WriteAllText(path, new JavaScriptSerializer().Serialize(value), new UTF8Encoding(false));
    }

    private static void OpenRunningApplication(string root)
    {
        DateTime deadline = DateTime.UtcNow.AddSeconds(60);
        while (DateTime.UtcNow < deadline)
        {
            if (IsPortOpen(ApiPort))
            {
                OpenExporter(root);
                return;
            }
            if (IsPortOpen(WebUiPort))
            {
                string path = Path.Combine(root, "napcat", "config", "webui.json");
                var config = ReadJsonObject(path);
                string token = config.ContainsKey("token") ? Convert.ToString(config["token"]) : "";
                if (!String.IsNullOrWhiteSpace(token))
                {
                    OpenUrl("http://localhost:" + WebUiPort + "/webui/web_login?token=" + Uri.EscapeDataString(token));
                    return;
                }
            }
            Thread.Sleep(500);
        }
        MessageBox.Show(
            "程序正在启动，但页面还没有就绪。请稍后再点击一次，或查看程序目录中的日志。",
            "QQChatExporter",
            MessageBoxButtons.OK,
            MessageBoxIcon.Information);
    }

    private static void WritePortableConfig(string root)
    {
        string path = Path.Combine(UserDataDir(root), "user-config.json");
        var config = ReadJsonObject(path);
        config["customOutputDir"] = Path.Combine(root, "exports");
        config["customScheduledExportDir"] = Path.Combine(root, "scheduled-exports");
        config["autoOpenBrowser"] = false;
        if (!config.ContainsKey("preferredFormats")) config["preferredFormats"] = new[] { "html" };
        if (!config.ContainsKey("theme")) config["theme"] = "auto";
        if (!config.ContainsKey("language")) config["language"] = "zh-CN";
        if (!config.ContainsKey("resourceLinkStrategy")) config["resourceLinkStrategy"] = "keep";
        if (!config.ContainsKey("includeSystemMessages")) config["includeSystemMessages"] = true;
        if (!config.ContainsKey("filterPureImageMessages")) config["filterPureImageMessages"] = false;
        WriteJsonObject(path, config);
    }

    private static string WriteNapCatConfig(string root)
    {
        string path = Path.Combine(root, "napcat", "config", "webui.json");
        var config = ReadJsonObject(path);
        string token = config.ContainsKey("token") ? Convert.ToString(config["token"]) : "";
        if (String.IsNullOrWhiteSpace(token))
        {
            token = CreateToken();
            config["token"] = token;
        }
        config["host"] = "127.0.0.1";
        config["port"] = WebUiPort;
        config["loginRate"] = 100;
        if (!config.ContainsKey("autoLoginAccount")) config["autoLoginAccount"] = "";
        config["disableWebUI"] = false;
        if (!config.ContainsKey("accessControlMode")) config["accessControlMode"] = "none";
        if (!config.ContainsKey("enableXForwardedFor")) config["enableXForwardedFor"] = false;
        if (!config.ContainsKey("enable2FA")) config["enable2FA"] = false;
        WriteJsonObject(path, config);
        return token;
    }

    private static string CreateToken()
    {
        byte[] bytes = new byte[16];
        using (var random = RandomNumberGenerator.Create()) random.GetBytes(bytes);
        return BitConverter.ToString(bytes).Replace("-", "").ToLowerInvariant();
    }

    private static void StartNode(string root)
    {
        string userProfile = Path.Combine(root, "userdata");
        var start = new ProcessStartInfo();
        start.FileName = Path.Combine(root, "node.exe");
        start.Arguments = "index.js";
        start.WorkingDirectory = root;
        start.UseShellExecute = false;
        start.CreateNoWindow = true;
        start.WindowStyle = ProcessWindowStyle.Hidden;
        var env = start.EnvironmentVariables;
        env["NAPCAT_QQ_DATA_DIR"] = Path.Combine(root, "data", "qq");
        env["NAPCAT_WORKDIR"] = Path.Combine(root, "napcat");
        env["NAPCAT_DISABLE_TIME_SYNC"] = "1";
        env["NAPCAT_DISABLE_BYPASS"] = "1";
        env.Remove("NAPCAT_QUICK_ACCOUNT");
        env["QCE_CONFIG_DIR"] = UserDataDir(root);
        env["QCE_NO_AUTO_OPEN"] = "1";
        env["QCE_SERVER_PORT"] = ApiPort.ToString();
        env["QCE_LOG_DIR"] = Path.Combine(root, "logs");
        env["QCE_LOG_FILE"] = Path.Combine(root, "logs", "qce-runtime.log");
        env["QCE_OUTPUT_DIR"] = Path.Combine(root, "exports");
        env["USERPROFILE"] = userProfile;
        env["HOME"] = userProfile;
        Process.Start(start);
    }

    private static void OpenExporter(string root)
    {
        string securityPath = Path.Combine(UserDataDir(root), "security.json");
        DateTime deadline = DateTime.UtcNow.AddSeconds(10);
        while (!File.Exists(securityPath) && DateTime.UtcNow < deadline) Thread.Sleep(250);
        if (!File.Exists(securityPath)) throw new TimeoutException("QCE 访问配置尚未生成，请稍后再试。");
        var security = ReadJsonObject(securityPath);
        string token = Convert.ToString(security["accessToken"]);
        OpenUrl("http://127.0.0.1:" + ApiPort + "/qce/auth?token=" + Uri.EscapeDataString(token));
    }

    private static void OpenUrl(string url)
    {
        Process.Start(new ProcessStartInfo(url) { UseShellExecute = true });
    }

    private static bool IsPortOpen(int port)
    {
        try
        {
            using (var client = new TcpClient())
            {
                IAsyncResult result = client.BeginConnect("127.0.0.1", port, null, null);
                if (!result.AsyncWaitHandle.WaitOne(600)) return false;
                client.EndConnect(result);
                return true;
            }
        }
        catch
        {
            return false;
        }
    }

    private static void StopPortableProcesses(string root, bool showMessage)
    {
        int stopped = 0;
        stopped += StopMatching(root, "qce-server");
        stopped += StopMatching(root, "node");
        stopped += StopMatching(root, "python");
        stopped += StopMatching(root, "QQChatExporter");
        if (showMessage)
        {
            MessageBox.Show(
                stopped > 0 ? "本地服务和还原进程已停止。" : "没有发现正在运行的本地服务或还原进程。",
                "停止 QQChatExporter",
                MessageBoxButtons.OK,
                MessageBoxIcon.Information);
        }
    }

    private static int StopMatching(string root, string processName)
    {
        int stopped = 0;
        string rootWithSlash = root.TrimEnd(Path.DirectorySeparatorChar) + Path.DirectorySeparatorChar;
        foreach (var process in Process.GetProcessesByName(processName))
        {
            try
            {
                if (process.Id == Process.GetCurrentProcess().Id) continue;
                string executable = process.MainModule.FileName;
                if (!executable.StartsWith(rootWithSlash, StringComparison.OrdinalIgnoreCase)) continue;
                process.Kill();
                process.WaitForExit(5000);
                stopped++;
            }
            catch
            {
                // 只结束程序目录内且可访问的进程，其他程序不受影响。
            }
            finally
            {
                process.Dispose();
            }
        }
        return stopped;
    }

    private sealed class LauncherControlForm : Form
    {
        private readonly string root;
        private readonly bool startServices;
        private readonly Label statusLabel;
        private readonly Button openButton;
        private readonly Button restoreButton;
        private readonly Button exitButton;

        public LauncherControlForm(string root, bool startServices)
        {
            this.root = root;
            this.startServices = startServices;
            Text = "QQChatExporter 控制台";
            StartPosition = FormStartPosition.CenterScreen;
            FormBorderStyle = FormBorderStyle.FixedSingle;
            MaximizeBox = false;
            ClientSize = new Size(440, 250);

            var title = new Label();
            title.Text = "QQChatExporter 本地服务";
            title.Font = new Font("Microsoft YaHei UI", 12F, FontStyle.Bold);
            title.AutoSize = true;
            title.Location = new Point(20, 16);
            Controls.Add(title);

            statusLabel = new Label();
            statusLabel.Text = startServices ? "正在启动后台服务……" : "正在连接已经运行的服务……";
            statusLabel.Font = new Font("Microsoft YaHei UI", 9F);
            statusLabel.Location = new Point(22, 57);
            statusLabel.Size = new Size(395, 60);
            Controls.Add(statusLabel);

            restoreButton = new Button();
            restoreButton.Text = "聊天记录还原（选择导出的 JSON）";
            restoreButton.Font = new Font("Microsoft YaHei UI", 9F, FontStyle.Bold);
            restoreButton.Location = new Point(22, 132);
            restoreButton.Size = new Size(394, 40);
            restoreButton.Click += RestoreButton_Click;
            Controls.Add(restoreButton);

            openButton = new Button();
            openButton.Text = "打开登录／导出页面";
            openButton.Font = new Font("Microsoft YaHei UI", 9F);
            openButton.Location = new Point(22, 185);
            openButton.Size = new Size(190, 43);
            openButton.Click += OpenButton_Click;
            Controls.Add(openButton);

            exitButton = new Button();
            exitButton.Text = "退出程序";
            exitButton.Font = new Font("Microsoft YaHei UI", 9F, FontStyle.Bold);
            exitButton.BackColor = Color.FromArgb(205, 55, 50);
            exitButton.ForeColor = Color.White;
            exitButton.FlatStyle = FlatStyle.Flat;
            exitButton.Location = new Point(226, 185);
            exitButton.Size = new Size(190, 43);
            exitButton.Click += ExitButton_Click;
            Controls.Add(exitButton);

            Load += LauncherControlForm_Load;
            FormClosing += LauncherControlForm_FormClosing;
        }

        private void LauncherControlForm_Load(object sender, EventArgs e)
        {
            RunInBackground(StartOrConnect);
        }

        private void StartOrConnect()
        {
            try
            {
                if (startServices) StartApplication(root);
                else OpenRunningApplication(root);
                SetStatus("后台服务正在运行。关闭本窗口或点击“退出程序”，都会同时停止 QQ 登录服务。");
            }
            catch (Exception error)
            {
                SetStatus("启动失败：" + error.Message);
                try
                {
                    BeginInvoke(new Action(() => MessageBox.Show(
                        this,
                        error.Message + "\r\n\r\n请确认已完整解压，并关闭占用 6099 或 40653 端口的其他程序。",
                        "QQChatExporter 启动失败",
                        MessageBoxButtons.OK,
                        MessageBoxIcon.Error)));
                }
                catch { }
            }
        }

        private void OpenButton_Click(object sender, EventArgs e)
        {
            RunInBackground(() =>
            {
                try { OpenRunningApplication(root); }
                catch (Exception error) { SetStatus("打开页面失败：" + error.Message); }
            });
        }

        private void RestoreButton_Click(object sender, EventArgs e)
        {
            var form = new RestoreForm(root);
            form.Show(this);
        }

        private void ExitButton_Click(object sender, EventArgs e)
        {
            Close();
        }

        private void LauncherControlForm_FormClosing(object sender, FormClosingEventArgs e)
        {
            openButton.Enabled = false;
            restoreButton.Enabled = false;
            exitButton.Enabled = false;
            statusLabel.Text = "正在停止后台服务，请稍候……";
            StopPortableProcesses(root, false);
        }

        private void RunInBackground(ThreadStart action)
        {
            var worker = new Thread(action);
            worker.IsBackground = true;
            worker.Start();
        }

        private void SetStatus(string text)
        {
            if (IsDisposed) return;
            try
            {
                if (InvokeRequired) BeginInvoke(new Action(() => { if (!IsDisposed) statusLabel.Text = text; }));
                else statusLabel.Text = text;
            }
            catch { }
        }
    }

}
