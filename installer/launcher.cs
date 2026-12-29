using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Windows.Forms;

[assembly: AssemblyTitle("HachiMic 配音工作室")]
[assembly: AssemblyDescription("HachiMic 哈基麦 · 独立桌面配音工作室")]
[assembly: AssemblyProduct("HachiMic 配音工作室")]
[assembly: AssemblyVersion("1.0.0.0")]
[assembly: AssemblyFileVersion("1.0.0.0")]

namespace HachiMicLauncher
{
    internal static class Program
    {
        [STAThread]
        private static int Main(string[] args)
        {
            Application.EnableVisualStyles();
            string baseDir = AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\', '/');
            string clientScript = Path.Combine(baseDir, "client", "hachimic_desktop.py");
            string hachiDir = Path.Combine(baseDir, "HachiMic");
            string bootstrapPs1 = Path.Combine(baseDir, "installer", "bootstrap.ps1");
            string pywExe = Path.Combine(baseDir, "venv-qwen", "Scripts", "pythonw.exe");
            string pyExe = Path.Combine(baseDir, "venv-qwen", "Scripts", "python.exe");

            if (!File.Exists(clientScript) && !File.Exists(bootstrapPs1))
            {
                MessageBox.Show(
                    "未找到 HachiMic 程序文件！\n\n请先右键将压缩包【全部解压缩】后再打开，或不要把「HachiMic配音工作室.exe」单独移出安装目录。",
                    "HachiMic 配音工作室",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Warning
                );
                return 1;
            }

            bool forceSetup = false;
            foreach (string a in args)
            {
                if (string.Equals(a, "--setup", StringComparison.OrdinalIgnoreCase))
                {
                    forceSetup = true;
                    break;
                }
            }

            try
            {
                if (!forceSetup && File.Exists(pywExe) && File.Exists(clientScript) && Directory.Exists(hachiDir))
                {
                    var psi = new ProcessStartInfo
                    {
                        FileName = pywExe,
                        Arguments = "\"" + clientScript + "\"",
                        WorkingDirectory = hachiDir,
                        UseShellExecute = false,
                        CreateNoWindow = true
                    };
                    Process.Start(psi);
                    return 0;
                }

                // Fresh PC or --setup requested: launch the bootstrapper which opens the graphical Setup Wizard.
                if (File.Exists(bootstrapPs1))
                {
                    var psi = new ProcessStartInfo
                    {
                        FileName = "powershell.exe",
                        Arguments = "-NoProfile -ExecutionPolicy Bypass -File \"" + bootstrapPs1 + "\"",
                        WorkingDirectory = baseDir,
                        UseShellExecute = true
                    };
                    Process.Start(psi);
                    return 0;
                }

                if (File.Exists(pyExe) && File.Exists(clientScript))
                {
                    var psi = new ProcessStartInfo
                    {
                        FileName = pyExe,
                        Arguments = "\"" + clientScript + "\"",
                        WorkingDirectory = hachiDir,
                        UseShellExecute = false,
                        CreateNoWindow = true
                    };
                    Process.Start(psi);
                    return 0;
                }

                MessageBox.Show(
                    "运行环境尚未就绪，且缺少引导脚本 installer\\bootstrap.ps1，请重新安装本软件。",
                    "HachiMic 配音工作室",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error
                );
                return 1;
            }
            catch (Exception ex)
            {
                MessageBox.Show(
                    "启动 HachiMic 失败：\n" + ex.Message,
                    "HachiMic 配音工作室",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error
                );
                return 1;
            }
        }
    }
}
