using System;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Threading;
using System.Windows.Forms;

internal static class AtelierBleuLauncher
{
    private const string RootDir = @"d:\末流";
    private const string Url = "http://127.0.0.1:7861";
    private const string HealthUrl = "http://127.0.0.1:7861/api/v1/health";

    [STAThread]
    private static int Main(string[] args)
    {
        string pythonw = Path.Combine(RootDir, @".venv\Scripts\pythonw.exe");
        string service = Path.Combine(RootDir, "service.py");
        string distIndex = Path.Combine(RootDir, @"dist\index.html");

        if (!File.Exists(pythonw) || !File.Exists(service))
        {
            MessageBox.Show(
                "未找到 Atelier Bleu 运行环境：\n" + pythonw + "\n请确认 d:\\末流 目录完整。",
                "Atelier Bleu 启动失败",
                MessageBoxButtons.OK,
                MessageBoxIcon.Error
            );
            return 1;
        }

        if (args.Length > 0 && string.Equals(args[0], "--check", StringComparison.OrdinalIgnoreCase))
        {
            return (File.Exists(distIndex) && FindBrowser() != null) ? 0 : 2;
        }

        if (!IsHealthy())
        {
            StartService(pythonw, service);
            bool ready = false;
            for (int i = 0; i < 75; i++)
            {
                Thread.Sleep(350);
                if (IsHealthy())
                {
                    ready = true;
                    break;
                }
            }
            if (!ready)
            {
                MessageBox.Show(
                    "Atelier Bleu 本地服务未能及时就绪（端口 7861）。\n请检查是否已有占用或查看日志。",
                    "Atelier Bleu 启动超时",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Warning
                );
                return 1;
            }
        }

        OpenAppWindow();
        return 0;
    }

    private static bool IsHealthy()
    {
        try
        {
            HttpWebRequest req = (HttpWebRequest)WebRequest.Create(HealthUrl);
            req.Method = "GET";
            req.Timeout = 1500;
            req.Proxy = null;
            using (HttpWebResponse resp = (HttpWebResponse)req.GetResponse())
            {
                return resp.StatusCode == HttpStatusCode.OK;
            }
        }
        catch
        {
            return false;
        }
    }

    private static void StartService(string pythonw, string service)
    {
        ProcessStartInfo psi = new ProcessStartInfo
        {
            FileName = pythonw,
            Arguments = "\"" + service + "\" --port 7861",
            WorkingDirectory = RootDir,
            UseShellExecute = false,
            CreateNoWindow = true,
            WindowStyle = ProcessWindowStyle.Hidden
        };
        Process.Start(psi);
    }

    private static string FindBrowser()
    {
        string[] candidates = new[]
        {
            @"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            @"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
            @"C:\Program Files\Google\Chrome\Application\chrome.exe",
            @"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"
        };
        foreach (string path in candidates)
        {
            if (File.Exists(path)) return path;
        }
        return null;
    }

    private static void OpenAppWindow()
    {
        string browser = FindBrowser();
        if (browser != null)
        {
            string profileDir = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "AtelierBleu",
                "app-window"
            );
            Directory.CreateDirectory(profileDir);
            Process.Start(new ProcessStartInfo
            {
                FileName = browser,
                Arguments = "--app=" + Url + " --window-size=1380,940 --user-data-dir=\"" + profileDir + "\"",
                UseShellExecute = false
            });
            return;
        }
        Process.Start(new ProcessStartInfo { FileName = Url, UseShellExecute = true });
    }
}
