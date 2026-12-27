using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Text;
using System.IO;
using System.Net;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

[assembly: System.Reflection.AssemblyTitle("NoiraLimai v5.0 — Мастер установки")]
[assembly: System.Reflection.AssemblyDescription("Умный установщик и деинсталлятор NoiraLimai v5.0: диагностика окружения, C++, Python 3.14, зависимости, FFmpeg, голоса Ноиры и локальная LLM Limai")]
[assembly: System.Reflection.AssemblyCompany("NoiraLimai")]
[assembly: System.Reflection.AssemblyProduct("NoiraLimai Setup")]
[assembly: System.Reflection.AssemblyCopyright("Copyright © 2026 NoiraLimai")]
[assembly: System.Reflection.AssemblyFileVersion("5.0.0.0")]
[assembly: System.Reflection.AssemblyVersion("5.0.0.0")]

namespace NoiraLimaiSetup
{
    public class ComponentCheckResult
    {
        public string Key;
        public string Title;
        public bool IsReady;
        public string StatusText;
        public string ActionText;
        public string DetailPath;
        public bool DefaultChecked;
        public List<string> MissingPackages = new List<string>();
    }

    public class SystemAuditReport
    {
        public string SourceRoot;
        public string TargetDir;
        public string OsName;
        public bool IsWindows10;
        public bool HasNvidiaGpu;
        public string GpuName;
        public string DetectedPython314Path;
        public string DetectedAnyPythonPath;
        public string DetectedPythonVersion;
        public string VenvPythonPath;
        public string TtsVenvPythonPath;
        public string ExistingVoicesXttsDir;
        public string ExistingSileroPath;
        public string ExistingFfmpegPath;
        public bool IsInstalledAtTarget;
        public List<ComponentCheckResult> Components = new List<ComponentCheckResult>();
    }

    static class Program
    {
        [DllImport("kernel32.dll")]
        static extern bool AttachConsole(int dwProcessId);

        [STAThread]
        static int Main(string[] args)
        {
            try
            {
                // TLS 1.2 для скачивания компонентов на Windows 10
                ServicePointManager.SecurityProtocol = (SecurityProtocolType)3072 | SecurityProtocolType.Tls11 | SecurityProtocolType.Tls;
            }
            catch { }

            bool checkOnly = false;
            bool jsonOut = false;
            bool silentMode = false;
            bool uninstallMode = false;
            bool keepData = false;
            bool keepDataExplicit = false;
            string customTarget = null;

            if (args != null)
            {
                foreach (string raw in args)
                {
                    if (raw == null) continue;
                    string a = raw.Trim();
                    string low = a.ToLowerInvariant();
                    if (low == "--check" || low == "/check") checkOnly = true;
                    else if (low == "--json" || low == "/json") jsonOut = true;
                    else if (low == "--silent" || low == "/silent") silentMode = true;
                    else if (low == "--uninstall" || low == "/uninstall") uninstallMode = true;
                    else if (low == "--keep-data" || low == "/keep-data") { keepData = true; keepDataExplicit = true; }
                    else if (low == "--remove-data" || low == "/remove-data") { keepData = false; keepDataExplicit = true; }
                    else if (low.StartsWith("--dir=")) customTarget = a.Substring(6).Trim().Trim('"');
                    else if (low.StartsWith("/dir=")) customTarget = a.Substring(5).Trim().Trim('"');
                }
            }

            if (checkOnly)
            {
                try { AttachConsole(-1); } catch { }
                string srcRoot = InstallerEngine.ResolveSourceRoot();
                string target = InstallerEngine.ResolveDefaultTargetDir(srcRoot, customTarget);
                SystemAuditReport report = InstallerEngine.AuditSystem(srcRoot, target);
                Console.OutputEncoding = Encoding.UTF8;
                if (jsonOut)
                {
                    Console.WriteLine(InstallerEngine.SerializeReportJson(report));
                }
                else
                {
                    InstallerEngine.PrintReportText(report);
                }
                return 0;
            }

            if (uninstallMode && silentMode)
            {
                try { AttachConsole(-1); } catch { }
                Console.OutputEncoding = Encoding.UTF8;
                string srcRoot = InstallerEngine.ResolveSourceRoot();
                string target = InstallerEngine.ResolveDefaultTargetDir(srcRoot, customTarget);
                bool effectiveKeepData = keepDataExplicit ? keepData : true;
                bool deferredDelete;
                bool ok = InstallerEngine.RunUninstall(target, effectiveKeepData, delegate(string line)
                {
                    Console.WriteLine(line);
                }, delegate(int pct, string phase) { }, out deferredDelete);
                if (ok && deferredDelete && !effectiveKeepData)
                {
                    InstallerEngine.ScheduleDeferredSelfDelete(target);
                }
                return ok ? 0 : 1;
            }

            if (silentMode)
            {
                try { AttachConsole(-1); } catch { }
                Console.OutputEncoding = Encoding.UTF8;
                string srcRoot = InstallerEngine.ResolveSourceRoot();
                string target = InstallerEngine.ResolveDefaultTargetDir(srcRoot, customTarget);
                SystemAuditReport report = InstallerEngine.AuditSystem(srcRoot, target);
                List<string> selected = new List<string>();
                foreach (ComponentCheckResult c in report.Components)
                {
                    if (c.DefaultChecked) selected.Add(c.Key);
                }
                bool ok = InstallerEngine.RunInstallation(report, selected, false, delegate(string line)
                {
                    Console.WriteLine(line);
                }, delegate(int pct, string phase) { });
                return ok ? 0 : 1;
            }

            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new SetupForm(customTarget, uninstallMode));
            return 0;
        }
    }

    static class InstallerEngine
    {
        public const string AppDisplayName = "NoiraLimai v5.0";
        public const string AppVersion = "5.0.0";
        public const string AppPublisher = "NoiraLimai";
        public const string UserAgent = "NoiraLimaiSetup/5.0";
        public const string GitHubRepoArchiveUrl = "https://github.com/inlaidmussel/NoiraLimai_Beta/archive/refs/heads/main.zip";
        public const string RunRegistryPath = @"Software\Microsoft\Windows\CurrentVersion\Run";
        public const string RunValueName = "NoiraLimai";
        public const string UninstallRegistryPath = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\NoiraLimai";

        public static readonly string[] CorePackages = new string[]
        {
            "PySide6:PySide6",
            "google.genai:google-genai",
            "playwright:playwright",
            "requests:requests",
            "aiohttp:aiohttp",
            "psutil:psutil",
            "discord:discord.py",
            "nacl:PyNaCl",
            "davey:davey",
            "audioop:audioop-lts",
            "yt_dlp:yt-dlp",
            "yandex_music:yandex-music",
            "edge_tts:edge-tts",
            "gradio_client:gradio_client",
            "telethon:Telethon",
            "python_socks:python-socks",
            "pyaes:pyaes",
            "rsa:rsa",
            "PIL:Pillow",
            "mss:mss",
            "pyautogui:PyAutoGUI",
            "pyperclip:pyperclip",
            "pygetwindow:PyGetWindow",
            "win32api:pywin32",
            "pycaw:pycaw",
            "comtypes:comtypes",
            "wmi:WMI",
            "uiautomation:uiautomation",
            "winocr:winocr",
            "sounddevice:sounddevice",
            "numpy:numpy",
            "torch:torch",
            "silero_vad:silero-vad",
            "speech_recognition:SpeechRecognition",
            "faster_whisper:faster-whisper",
            "onnxruntime:onnxruntime",
            "openwakeword:openwakeword"
        };

        public static readonly string[] CleanSkipDirs = new string[]
        {
            "__pycache__", ".git", ".pytest_cache", ".ruff_cache",
            ".venv", ".venv_tts", "venv", "data",
            "tts_cache", "music_cache", "voices", "models", "tools",
            "installer", "payload", "dist", "build",
            "Clips", "downloaded_youtube", "browser_profiles",
            "generated_images", "generated_videos"
        };

        public static readonly string[] CleanSkipFiles = new string[]
        {
            ".env",
            "assistant_settings.json",
            "config.json",
            "integrations_config.json",
            "yandex_music_config.json",
            "scenarios.json",
            "todo_tasks.json",
            "app_index.json",
            "custom_commands.json",
            "auto_profiles.json",
            "local_playlists.json",
            "gmail_seen_ids.json",
            "chat_history.json",
            "discord_config.json",
            "authorized_users.json",
            "voice_config.json",
            "playlists.json",
            "bot_control_bridge.json",
            "discord_incoming.json",
            "discord_outgoing.json",
            "discord_activity.json",
            "bot_config.json",
            "control_bridge.json",
            "antigravity_bridge.json",
            "dialog_bridge.json",
            "tg_incoming.json",
            "tg_responses.json",
            "telegram_activity.json",
            "startup_debug.txt",
            "@automationlog.txt"
        };

        public static readonly string[] PreservedDataDirs = new string[]
        {
            "data", "models", "voices", "Clips",
            "downloaded_youtube", "browser_profiles",
            "generated_images", "generated_videos"
        };

        public static bool IsSkippedDataFileName(string name)
        {
            string low = (name ?? "").ToLowerInvariant();
            if (low.EndsWith(".log") || low.Contains(".log.")) return true;
            if (low.EndsWith(".session") || low.EndsWith(".session-journal")) return true;
            if (low.EndsWith(".db") || low.EndsWith(".sqlite") || low.EndsWith(".sqlite3") || low.EndsWith(".sqlite-wal") || low.EndsWith(".sqlite-shm")) return true;
            if (low.EndsWith(".env") && low != ".env.example") return true;
            if (low.EndsWith(".pyc") || low.EndsWith(".lnk")) return true;
            foreach (string sf in CleanSkipFiles)
            {
                if (string.Equals(low, sf, StringComparison.OrdinalIgnoreCase)) return true;
            }
            return false;
        }

        public static bool IsUserDataFileName(string name)
        {
            string low = (name ?? "").ToLowerInvariant();
            if (low == ".env") return true;
            if (low.EndsWith(".env") && low != ".env.example") return true;
            if (low.EndsWith(".session") || low.EndsWith(".session-journal")) return true;
            if (low.EndsWith(".db") || low.EndsWith(".sqlite") || low.EndsWith(".sqlite3") || low.EndsWith(".sqlite-wal") || low.EndsWith(".sqlite-shm")) return true;
            foreach (string sf in CleanSkipFiles)
            {
                if (string.Equals(low, sf, StringComparison.OrdinalIgnoreCase)) return true;
            }
            return false;
        }

        public static string ResolveSourceRoot()
        {
            string exeDir = AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\', '/');
            if (Directory.Exists(Path.Combine(exeDir, "Assistant")) || Directory.Exists(Path.Combine(exeDir, "installer")))
                return exeDir;
            DirectoryInfo parent = Directory.GetParent(exeDir);
            if (parent != null && Directory.Exists(Path.Combine(parent.FullName, "Assistant")))
                return parent.FullName;
            return exeDir;
        }

        public static string ResolveDefaultTargetDir(string sourceRoot, string overrideDir)
        {
            if (!string.IsNullOrEmpty(overrideDir)) return Path.GetFullPath(overrideDir);
            if (File.Exists(Path.Combine(sourceRoot, "Assistant", "app.py")))
                return sourceRoot;
            string localApp = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            return Path.Combine(localApp, "NoiraLimai");
        }

        public static string PayloadDir(string sourceRoot)
        {
            string p1 = Path.Combine(sourceRoot, "installer", "payload");
            if (Directory.Exists(p1)) return p1;
            string p2 = Path.Combine(sourceRoot, "payload");
            if (Directory.Exists(p2)) return p2;
            return p1;
        }

        public static bool IsInstalledInDirectory(string targetDir)
        {
            if (string.IsNullOrEmpty(targetDir) || !Directory.Exists(targetDir)) return false;
            return File.Exists(Path.Combine(targetDir, "Assistant", "app.py"))
                || File.Exists(Path.Combine(targetDir, "Assistant", "NoiraLimai.exe"));
        }

        public static bool IsAutostartEnabledFor(string targetDir)
        {
            try
            {
                using (RegistryKey rk = Registry.CurrentUser.OpenSubKey(RunRegistryPath, false))
                {
                    if (rk == null) return false;
                    object val = rk.GetValue(RunValueName);
                    if (val == null) return false;
                    string s = val.ToString();
                    if (string.IsNullOrEmpty(targetDir)) return !string.IsNullOrEmpty(s);
                    string exe = Path.Combine(targetDir, "Assistant", "NoiraLimai.exe");
                    return s.IndexOf(exe, StringComparison.OrdinalIgnoreCase) >= 0;
                }
            }
            catch { return false; }
        }

        public static void SetAutostart(string targetDir, bool enabled, Action<string> log)
        {
            try
            {
                using (RegistryKey rk = Registry.CurrentUser.OpenSubKey(RunRegistryPath, true))
                {
                    if (rk == null) return;
                    if (enabled)
                    {
                        string exe = Path.Combine(targetDir, "Assistant", "NoiraLimai.exe");
                        rk.SetValue(RunValueName, "\"" + exe + "\"");
                        if (log != null) log("[OK] Автозагрузка Windows включена (" + exe + ").");
                    }
                    else
                    {
                        if (rk.GetValue(RunValueName) != null)
                        {
                            rk.DeleteValue(RunValueName, false);
                            if (log != null) log("[OK] Автозагрузка Windows отключена.");
                        }
                    }
                }
            }
            catch (Exception ex)
            {
                if (log != null) log("[ПРЕДУПРЕЖДЕНИЕ] Не удалось обновить автозагрузку: " + ex.Message);
            }
        }

        public static long EstimateDirectorySizeKb(string dirPath)
        {
            long bytes = 0;
            try
            {
                Stack<string> stack = new Stack<string>();
                stack.Push(dirPath);
                int fileLimit = 25000;
                int seen = 0;
                while (stack.Count > 0 && seen < fileLimit)
                {
                    string cur = stack.Pop();
                    string[] files;
                    try { files = Directory.GetFiles(cur); } catch { continue; }
                    foreach (string f in files)
                    {
                        seen++;
                        if (seen > fileLimit) break;
                        try { bytes += new FileInfo(f).Length; } catch { }
                    }
                    string[] dirs;
                    try { dirs = Directory.GetDirectories(cur); } catch { continue; }
                    foreach (string d in dirs)
                    {
                        stack.Push(d);
                    }
                }
            }
            catch { }
            long kb = bytes / 1024L;
            return kb > 0 ? kb : 1024L;
        }

        public static void RegisterUninstallEntry(string targetDir, Action<string> log)
        {
            try
            {
                string selfExe = Process.GetCurrentProcess().MainModule.FileName;
                string uninstallExe = Path.Combine(targetDir, "NoiraLimai_Uninstall.exe");
                if (File.Exists(selfExe) && !PathsEqual(selfExe, uninstallExe))
                {
                    File.Copy(selfExe, uninstallExe, true);
                }

                string launcherExe = Path.Combine(targetDir, "Assistant", "NoiraLimai.exe");
                long sizeKb = EstimateDirectorySizeKb(targetDir);
                int sizeDword = sizeKb > int.MaxValue ? int.MaxValue : (int)sizeKb;

                using (RegistryKey rk = Registry.CurrentUser.CreateSubKey(UninstallRegistryPath))
                {
                    if (rk == null) return;
                    rk.SetValue("DisplayName", AppDisplayName);
                    rk.SetValue("DisplayVersion", AppVersion);
                    rk.SetValue("Publisher", AppPublisher);
                    rk.SetValue("InstallLocation", targetDir);
                    rk.SetValue("DisplayIcon", launcherExe);
                    rk.SetValue("UninstallString", "\"" + uninstallExe + "\" --uninstall --dir=\"" + targetDir + "\"");
                    rk.SetValue("QuietUninstallString", "\"" + uninstallExe + "\" --uninstall --silent --keep-data --dir=\"" + targetDir + "\"");
                    rk.SetValue("NoModify", 1, RegistryValueKind.DWord);
                    rk.SetValue("NoRepair", 1, RegistryValueKind.DWord);
                    rk.SetValue("EstimatedSize", sizeDword, RegistryValueKind.DWord);
                }
                if (log != null) log("[OK] Приложение зарегистрировано в «Установка и удаление программ» (HKCU).");
            }
            catch (Exception ex)
            {
                if (log != null) log("[ПРЕДУПРЕЖДЕНИЕ] Не удалось зарегистрировать деинсталлятор: " + ex.Message);
            }
        }

        public static SystemAuditReport AuditSystem(string sourceRoot, string targetDir)
        {
            SystemAuditReport rep = new SystemAuditReport();
            rep.SourceRoot = sourceRoot;
            rep.TargetDir = targetDir;
            rep.IsInstalledAtTarget = IsInstalledInDirectory(targetDir);

            CheckOs(rep);
            rep.Components.Add(CheckVcRedist());
            rep.Components.Add(CheckPython(rep));
            rep.Components.Add(CheckCoreDependencies(rep));
            rep.Components.Add(CheckTtsRuntime(rep));
            rep.Components.Add(CheckVoices(rep));
            rep.Components.Add(CheckFfmpeg(rep));
            rep.Components.Add(CheckLimaiLlm(rep));
            rep.Components.Add(CheckPostSetup(rep));

            return rep;
        }

        private static void CheckOs(SystemAuditReport rep)
        {
            string prodName = "Windows";
            int buildNum = 0;
            try
            {
                using (RegistryKey rk = Registry.LocalMachine.OpenSubKey(@"SOFTWARE\Microsoft\Windows NT\CurrentVersion"))
                {
                    if (rk != null)
                    {
                        object pn = rk.GetValue("ProductName");
                        object cb = rk.GetValue("CurrentBuildNumber") ?? rk.GetValue("CurrentBuild");
                        if (pn != null) prodName = pn.ToString();
                        if (cb != null) int.TryParse(cb.ToString(), out buildNum);
                    }
                }
            }
            catch { }

            rep.IsWindows10 = (buildNum > 0 && buildNum < 22000 && prodName.IndexOf("Windows 10", StringComparison.OrdinalIgnoreCase) >= 0);
            if (buildNum >= 22000 && prodName.IndexOf("Windows 10", StringComparison.OrdinalIgnoreCase) >= 0)
            {
                prodName = prodName.Replace("Windows 10", "Windows 11");
            }
            rep.OsName = prodName + (buildNum > 0 ? " (Build " + buildNum + ")" : "");
        }

        private static ComponentCheckResult CheckVcRedist()
        {
            ComponentCheckResult res = new ComponentCheckResult();
            res.Key = "vcpp";
            res.Title = "Visual C++ 2015–2022 (x64)";
            bool regOk = false;
            string ver = "";
            try
            {
                using (RegistryKey rk = Registry.LocalMachine.OpenSubKey(@"SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64"))
                {
                    if (rk != null)
                    {
                        object inst = rk.GetValue("Installed");
                        object v = rk.GetValue("Version");
                        if (inst != null && Convert.ToInt32(inst) == 1) regOk = true;
                        if (v != null) ver = v.ToString();
                    }
                }
            }
            catch { }

            string sysDll = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.System), "vcruntime140.dll");
            string sysDll1 = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.System), "vcruntime140_1.dll");
            bool dllOk = File.Exists(sysDll) && File.Exists(sysDll1);

            res.IsReady = regOk && dllOk;
            res.DetailPath = sysDll;
            if (res.IsReady)
            {
                res.StatusText = "Установлен (" + (string.IsNullOrEmpty(ver) ? "x64" : ver) + ")";
                res.ActionText = "Пропустить";
                res.DefaultChecked = false;
            }
            else
            {
                res.StatusText = "Не найден (нужен для PyTorch и PySide6)";
                res.ActionText = "Установить";
                res.DefaultChecked = true;
            }
            return res;
        }

        public static List<string> DiscoverAllPythonExecutables()
        {
            List<string> candidates = new List<string>();
            string localApp = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);

            foreach (string ver in new string[] { "3.14", "3.13", "3.12", "3.11", "3.15" })
            {
                AddPythonReg(Registry.CurrentUser, @"SOFTWARE\Python\PythonCore\" + ver + @"\InstallPath", candidates);
                AddPythonReg(Registry.LocalMachine, @"SOFTWARE\Python\PythonCore\" + ver + @"\InstallPath", candidates);
            }

            string pyMgr = Path.Combine(localApp, "Python");
            if (Directory.Exists(pyMgr))
            {
                foreach (string ver in new string[] { "3.14", "3.13", "3.12", "3.11", "3.15" })
                {
                    try
                    {
                        foreach (string d in Directory.GetDirectories(pyMgr, "pythoncore-" + ver + "*"))
                            candidates.Add(Path.Combine(d, "python.exe"));
                    }
                    catch { }
                }
            }

            string userProg = Path.Combine(localApp, "Programs", "Python");
            foreach (string tag in new string[] { "Python314", "Python313", "Python312", "Python311", "Python315" })
            {
                candidates.Add(Path.Combine(@"C:\" + tag, "python.exe"));
                candidates.Add(Path.Combine(userProg, tag, "python.exe"));
                candidates.Add(Path.Combine(@"C:\Program Files\" + tag, "python.exe"));
            }

            string pathEnv = Environment.GetEnvironmentVariable("PATH") ?? "";
            foreach (string d in pathEnv.Split(';'))
            {
                string t = d.Trim();
                if (t.Length == 0 || t.IndexOf("WindowsApps", StringComparison.OrdinalIgnoreCase) >= 0) continue;
                candidates.Add(Path.Combine(t, "python.exe"));
            }

            List<string> unique = new List<string>();
            HashSet<string> seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            foreach (string c in candidates)
            {
                try
                {
                    if (!File.Exists(c)) continue;
                    string full = Path.GetFullPath(c);
                    if (seen.Add(full)) unique.Add(full);
                }
                catch { }
            }
            return unique;
        }

        private static void AddPythonReg(RegistryKey root, string keyPath, List<string> list)
        {
            try
            {
                using (RegistryKey rk = root.OpenSubKey(keyPath))
                {
                    if (rk == null) return;
                    string exe = rk.GetValue("ExecutablePath") as string;
                    string dir = rk.GetValue(null) as string;
                    if (!string.IsNullOrEmpty(exe)) list.Add(exe);
                    if (!string.IsNullOrEmpty(dir)) list.Add(Path.Combine(dir, "python.exe"));
                }
            }
            catch { }
        }

        private static string QueryPythonVersion(string pythonExe)
        {
            try
            {
                ProcessStartInfo psi = new ProcessStartInfo(pythonExe, "-c \"import sys; print(f'{sys.version_info[0]}.{sys.version_info[1]}.{sys.version_info[2]}')\"");
                psi.UseShellExecute = false;
                psi.RedirectStandardOutput = true;
                psi.RedirectStandardError = false;
                psi.CreateNoWindow = true;
                using (Process p = Process.Start(psi))
                {
                    string outStr = p.StandardOutput.ReadToEnd().Trim();
                    if (!p.WaitForExit(4000))
                    {
                        try { p.Kill(); } catch { }
                        return "";
                    }
                    return outStr;
                }
            }
            catch { return ""; }
        }

        private static bool IsPython311To314(string ver)
        {
            if (string.IsNullOrEmpty(ver)) return false;
            return ver.StartsWith("3.14.") || ver.StartsWith("3.13.") || ver.StartsWith("3.12.") || ver.StartsWith("3.11.");
        }

        private static ComponentCheckResult CheckPython(SystemAuditReport rep)
        {
            ComponentCheckResult res = new ComponentCheckResult();
            res.Key = "python";
            res.Title = "Python 3.14 (рекомендуемый 64-bit)";

            List<string> exes = DiscoverAllPythonExecutables();
            foreach (string exe in exes)
            {
                string ver = QueryPythonVersion(exe);
                if (string.IsNullOrEmpty(ver)) continue;
                if (string.IsNullOrEmpty(rep.DetectedAnyPythonPath))
                {
                    rep.DetectedAnyPythonPath = exe;
                    rep.DetectedPythonVersion = ver;
                }
                if (IsPython311To314(ver))
                {
                    rep.DetectedPython314Path = exe;
                    rep.DetectedPythonVersion = ver;
                    break;
                }
            }

            if (!string.IsNullOrEmpty(rep.DetectedPython314Path))
            {
                res.IsReady = true;
                res.DetailPath = rep.DetectedPython314Path;
                res.StatusText = "Найден Python " + rep.DetectedPythonVersion;
                res.ActionText = "Пропустить";
                res.DefaultChecked = false;
            }
            else if (!string.IsNullOrEmpty(rep.DetectedAnyPythonPath))
            {
                res.IsReady = false;
                res.DetailPath = rep.DetectedAnyPythonPath;
                res.StatusText = "Найден Python " + rep.DetectedPythonVersion + " (нужен 3.14 для openWakeWord/XTTS)";
                res.ActionText = "Установить 3.14.0";
                res.DefaultChecked = true;
            }
            else
            {
                res.IsReady = false;
                res.StatusText = "Не найден";
                res.ActionText = "Установить 3.14.0";
                res.DefaultChecked = true;
            }
            return res;
        }

        private static List<string> ProbeMissingPythonModules(string pythonExe, string[] pairs)
        {
            List<string> missing = new List<string>();
            if (string.IsNullOrEmpty(pythonExe) || !File.Exists(pythonExe))
            {
                foreach (string pair in pairs) missing.Add(pair.Split(':')[1]);
                return missing;
            }

            StringBuilder checks = new StringBuilder();
            checks.Append("import importlib.util, sys\nmissing=[]\n");
            foreach (string pair in pairs)
            {
                string[] parts = pair.Split(':');
                if (parts[0] == "audioop")
                {
                    checks.Append("if sys.version_info >= (3, 13):\n");
                    checks.Append(" try:\n  _ok = importlib.util.find_spec('audioop') is not None\n except Exception:\n  _ok = False\n if not _ok: missing.append('audioop-lts')\n");
                    continue;
                }
                checks.Append("try:\n _ok = importlib.util.find_spec('").Append(parts[0]).Append("') is not None\nexcept Exception:\n _ok = False\nif not _ok: missing.append('").Append(parts[1]).Append("')\n");
            }
            string script = checks.ToString() + "print('|'.join(missing))";

            try
            {
                ProcessStartInfo psi = new ProcessStartInfo(pythonExe, "-c \"" + script.Replace("\"", "\\\"") + "\"");
                psi.UseShellExecute = false;
                psi.RedirectStandardOutput = true;
                psi.RedirectStandardError = false;
                psi.CreateNoWindow = true;
                using (Process p = Process.Start(psi))
                {
                    string outStr = p.StandardOutput.ReadToEnd().Trim();
                    if (!p.WaitForExit(12000))
                    {
                        try { p.Kill(); } catch { }
                        foreach (string pair in pairs) missing.Add(pair.Split(':')[1]);
                        return missing;
                    }
                    if (p.ExitCode != 0)
                    {
                        foreach (string pair in pairs) missing.Add(pair.Split(':')[1]);
                        return missing;
                    }
                    if (!string.IsNullOrEmpty(outStr))
                    {
                        foreach (string m in outStr.Split('|'))
                        {
                            if (!string.IsNullOrEmpty(m.Trim())) missing.Add(m.Trim());
                        }
                    }
                }
            }
            catch
            {
                foreach (string pair in pairs) missing.Add(pair.Split(':')[1]);
            }
            return missing;
        }

        private static ComponentCheckResult CheckCoreDependencies(SystemAuditReport rep)
        {
            ComponentCheckResult res = new ComponentCheckResult();
            res.Key = "core_deps";
            res.Title = "Зависимости и .venv (PySide6, NoiraMusic, AI, голос, боты)";

            string venvPy = Path.Combine(rep.TargetDir, ".venv", "Scripts", "python.exe");
            rep.VenvPythonPath = File.Exists(venvPy) ? venvPy : "";

            string probePy = !string.IsNullOrEmpty(rep.VenvPythonPath) ? rep.VenvPythonPath : rep.DetectedPython314Path;
            if (string.IsNullOrEmpty(probePy)) probePy = rep.DetectedAnyPythonPath;

            if (string.IsNullOrEmpty(probePy))
            {
                res.IsReady = false;
                res.StatusText = "Окружение .venv не создано";
                res.ActionText = "Создать .venv";
                res.DefaultChecked = true;
                return res;
            }

            List<string> missing = ProbeMissingPythonModules(probePy, CorePackages);
            res.MissingPackages = missing;
            res.DetailPath = probePy;

            if (missing.Count == 0 && !string.IsNullOrEmpty(rep.VenvPythonPath))
            {
                res.IsReady = true;
                res.StatusText = "Все " + CorePackages.Length + " модулей установлены (.venv)";
                res.ActionText = "Пропустить";
                res.DefaultChecked = false;
            }
            else if (missing.Count == 0)
            {
                res.IsReady = false;
                res.StatusText = "Пакеты есть в системе, но нет .venv";
                res.ActionText = "Создать .venv";
                res.DefaultChecked = true;
            }
            else
            {
                res.IsReady = false;
                string preview = missing.Count <= 3 ? string.Join(", ", missing.ToArray()) : (missing.Count + " пакетов");
                res.StatusText = "Не хватает: " + preview;
                res.ActionText = "Доустановить";
                res.DefaultChecked = true;
            }
            return res;
        }

        private static void DetectGpu(SystemAuditReport rep)
        {
            try
            {
                ProcessStartInfo psi = new ProcessStartInfo("nvidia-smi", "--query-gpu=name --format=csv,noheader");
                psi.UseShellExecute = false;
                psi.RedirectStandardOutput = true;
                psi.RedirectStandardError = false;
                psi.CreateNoWindow = true;
                using (Process p = Process.Start(psi))
                {
                    string outStr = p.StandardOutput.ReadToEnd().Trim();
                    if (!p.WaitForExit(3000))
                    {
                        try { p.Kill(); } catch { }
                        return;
                    }
                    if (p.ExitCode == 0 && !string.IsNullOrEmpty(outStr))
                    {
                        rep.HasNvidiaGpu = true;
                        rep.GpuName = outStr.Split('\n')[0].Trim();
                    }
                }
            }
            catch { }
        }

        private static ComponentCheckResult CheckTtsRuntime(SystemAuditReport rep)
        {
            DetectGpu(rep);
            ComponentCheckResult res = new ComponentCheckResult();
            res.Key = "tts_deps";
            res.Title = "Движок синтеза речи (Coqui XTTS-v2)";

            string parentDir = Directory.GetParent(rep.TargetDir) != null ? Directory.GetParent(rep.TargetDir).FullName : rep.TargetDir;
            string[] candidates = new string[]
            {
                Path.Combine(rep.TargetDir, ".venv_tts", "Scripts", "python.exe"),
                Path.Combine(rep.TargetDir, "tts_venv", "Scripts", "python.exe"),
                Path.Combine(parentDir, "tts_models_sandbox", ".venv", "Scripts", "python.exe"),
                Path.Combine(rep.TargetDir, ".venv", "Scripts", "python.exe")
            };

            string foundPy = "";
            foreach (string c in candidates)
            {
                if (!File.Exists(c)) continue;
                List<string> miss = ProbeMissingPythonModules(c, new string[] { "TTS:coqui-tts", "transformers:transformers", "torch:torch", "torchaudio:torchaudio" });
                if (miss.Count == 0)
                {
                    foundPy = c;
                    break;
                }
            }
            rep.TtsVenvPythonPath = foundPy;

            string gpuHint = rep.HasNvidiaGpu ? ("GPU: " + rep.GpuName) : "CPU-режим";
            if (!string.IsNullOrEmpty(foundPy))
            {
                res.IsReady = true;
                res.DetailPath = foundPy;
                res.StatusText = "Готов (" + gpuHint + ")";
                res.ActionText = "Пропустить";
                res.DefaultChecked = false;
            }
            else
            {
                res.IsReady = false;
                res.StatusText = "Не установлен (" + gpuHint + ")";
                res.ActionText = "Установить";
                res.DefaultChecked = true;
            }
            return res;
        }

        private static ComponentCheckResult CheckVoices(SystemAuditReport rep)
        {
            ComponentCheckResult res = new ComponentCheckResult();
            res.Key = "voices";
            res.Title = "Голоса Ноиры (XTTS-v2 + Silero v4)";

            string parentDir = Directory.GetParent(rep.TargetDir) != null ? Directory.GetParent(rep.TargetDir).FullName : rep.TargetDir;
            string[] xttsCandidates = new string[]
            {
                Path.Combine(rep.TargetDir, "voices", "xtts_v2"),
                Path.Combine(rep.TargetDir, "models", "xtts_v2"),
                Path.Combine(rep.TargetDir, "Assistant", "models", "xtts_v2"),
                Path.Combine(parentDir, "tts_models_sandbox", "local_tts", "xtts_v2")
            };

            foreach (string dir in xttsCandidates)
            {
                string model = Path.Combine(dir, "model.pth");
                string cfg = Path.Combine(dir, "config.json");
                string spk = Path.Combine(dir, "speakers_xtts.pth");
                if (File.Exists(model) && File.Exists(cfg) && File.Exists(spk) && new FileInfo(model).Length > 100000000L)
                {
                    rep.ExistingVoicesXttsDir = dir;
                    break;
                }
            }

            string[] sileroCandidates = new string[]
            {
                Path.Combine(rep.TargetDir, "voices", "silero_v4", "v4_ru.pt"),
                Path.Combine(parentDir, "tts_models_sandbox", "local_tts", "silero_v4", "v4_ru.pt")
            };
            foreach (string sp in sileroCandidates)
            {
                if (File.Exists(sp))
                {
                    rep.ExistingSileroPath = sp;
                    break;
                }
            }

            if (!string.IsNullOrEmpty(rep.ExistingVoicesXttsDir) && !string.IsNullOrEmpty(rep.ExistingSileroPath))
            {
                res.IsReady = true;
                res.DetailPath = rep.ExistingVoicesXttsDir;
                res.StatusText = "Найдены (XTTS-v2 + Silero v4)";
                res.ActionText = "Пропустить";
                res.DefaultChecked = false;
            }
            else
            {
                res.IsReady = false;
                res.StatusText = string.IsNullOrEmpty(rep.ExistingVoicesXttsDir) ? "Модели XTTS-v2 не установлены" : "Не найден Silero v4";
                res.ActionText = "Установить";
                res.DefaultChecked = true;
            }
            return res;
        }

        private static ComponentCheckResult CheckFfmpeg(SystemAuditReport rep)
        {
            ComponentCheckResult res = new ComponentCheckResult();
            res.Key = "ffmpeg";
            res.Title = "FFmpeg (NoiraMusic, клипы и Discord-аудио)";

            string localFf = Path.Combine(rep.TargetDir, "tools", "ffmpeg", "ffmpeg.exe");
            if (File.Exists(localFf))
            {
                rep.ExistingFfmpegPath = localFf;
            }
            else
            {
                string pathEnv = Environment.GetEnvironmentVariable("PATH") ?? "";
                foreach (string d in pathEnv.Split(';'))
                {
                    string t = d.Trim();
                    if (t.Length == 0) continue;
                    string cand = Path.Combine(t, "ffmpeg.exe");
                    if (File.Exists(cand)) { rep.ExistingFfmpegPath = cand; break; }
                }
            }

            if (!string.IsNullOrEmpty(rep.ExistingFfmpegPath))
            {
                res.IsReady = true;
                res.DetailPath = rep.ExistingFfmpegPath;
                res.StatusText = "Найден (" + Path.GetFileName(Path.GetDirectoryName(rep.ExistingFfmpegPath)) + ")";
                res.ActionText = "Пропустить";
                res.DefaultChecked = false;
            }
            else
            {
                res.IsReady = false;
                res.StatusText = "Не найден в PATH и tools\\ffmpeg";
                res.ActionText = "Установить";
                res.DefaultChecked = true;
            }
            return res;
        }

        private static ComponentCheckResult CheckLimaiLlm(SystemAuditReport rep)
        {
            ComponentCheckResult res = new ComponentCheckResult();
            res.Key = "limai_llm";
            res.Title = "Локальная LLM Limai (Qwen2.5-3B, опционально)";

            string foundGguf = null;
            string[] modelDirs = new string[]
            {
                Path.Combine(rep.TargetDir, "models", "limai"),
                Path.Combine(rep.TargetDir, "Assistant", "models", "limai")
            };
            foreach (string mDir in modelDirs)
            {
                if (!Directory.Exists(mDir)) continue;
                string[] ggufs = Directory.GetFiles(mDir, "*.gguf", SearchOption.TopDirectoryOnly);
                if (ggufs.Length > 0 && new FileInfo(ggufs[0]).Length > 50L * 1024L * 1024L)
                {
                    foundGguf = ggufs[0];
                    break;
                }
            }

            bool runtimeOk = false;
            string venvPy = !string.IsNullOrEmpty(rep.VenvPythonPath) && File.Exists(rep.VenvPythonPath) ? rep.VenvPythonPath : "";
            if (!string.IsNullOrEmpty(venvPy))
            {
                try
                {
                    ProcessStartInfo psi = new ProcessStartInfo(venvPy, "-c \"import llama_cpp\"");
                    psi.UseShellExecute = false;
                    psi.CreateNoWindow = true;
                    using (Process p = Process.Start(psi))
                    {
                        p.WaitForExit(5000);
                        runtimeOk = (p.ExitCode == 0);
                    }
                }
                catch { runtimeOk = false; }
            }

            if (runtimeOk && !string.IsNullOrEmpty(foundGguf))
            {
                res.IsReady = true;
                res.DetailPath = foundGguf;
                res.StatusText = "Модель Limai и llama-cpp-python готовы";
                res.ActionText = "Пропустить";
                res.DefaultChecked = false;
            }
            else if (!string.IsNullOrEmpty(foundGguf) && !runtimeOk)
            {
                res.IsReady = false;
                res.DetailPath = foundGguf;
                res.StatusText = "GGUF найдена, нужен llama-cpp-python";
                res.ActionText = "Доустановить";
                res.DefaultChecked = true;
            }
            else
            {
                res.IsReady = false;
                res.StatusText = "Не установлена (доступны Gemini API и Pro Web)";
                res.ActionText = "Установить";
                res.DefaultChecked = false;
            }
            return res;
        }

        private static bool HasDesktopShortcut()
        {
            string[] candidates = new string[] { "NoiraLimai v5.0.lnk", "NoiraLimai.lnk" };
            string desktop = Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
            string userDesktop = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), "Desktop");
            foreach (string sc in candidates)
            {
                if (!string.IsNullOrEmpty(desktop) && File.Exists(Path.Combine(desktop, sc))) return true;
                if (!string.IsNullOrEmpty(userDesktop) && File.Exists(Path.Combine(userDesktop, sc))) return true;
            }
            return false;
        }

        private static ComponentCheckResult CheckPostSetup(SystemAuditReport rep)
        {
            ComponentCheckResult res = new ComponentCheckResult();
            res.Key = "post";
            res.Title = "Настройка (.env, DAVE E2EE патч, ярлык v5.0)";

            bool hasEnv = File.Exists(Path.Combine(rep.TargetDir, ".env"));
            bool hasLnk = HasDesktopShortcut();
            bool hasApp = File.Exists(Path.Combine(rep.TargetDir, "Assistant", "app.py"));
            bool hasExe = File.Exists(Path.Combine(rep.TargetDir, "Assistant", "NoiraLimai.exe"));

            bool davePatched = true;
            string py = !string.IsNullOrEmpty(rep.VenvPythonPath) && File.Exists(rep.VenvPythonPath) ? rep.VenvPythonPath : "";
            string patchScript = Path.Combine(rep.TargetDir, "apply_dave_patch.py");
            if (!string.IsNullOrEmpty(py) && File.Exists(patchScript))
            {
                try
                {
                    ProcessStartInfo psi = new ProcessStartInfo(py, "\"" + patchScript + "\" --check");
                    psi.UseShellExecute = false;
                    psi.CreateNoWindow = true;
                    using (Process p = Process.Start(psi))
                    {
                        p.WaitForExit(5000);
                        davePatched = (p.ExitCode == 0);
                    }
                }
                catch { davePatched = false; }
            }

            if (hasApp && hasExe && hasEnv && hasLnk && davePatched)
            {
                res.IsReady = true;
                res.StatusText = "Файлы, .env, патч DAVE и ярлык готовы";
                res.ActionText = "Пропустить";
                res.DefaultChecked = false;
            }
            else
            {
                List<string> miss = new List<string>();
                if (!hasApp) miss.Add("файлы");
                if (!hasExe) miss.Add("лаунчер");
                if (!hasEnv) miss.Add(".env");
                if (!davePatched) miss.Add("DAVE");
                if (!hasLnk) miss.Add("ярлык");
                res.IsReady = false;
                res.StatusText = "Требуется: " + string.Join(", ", miss.ToArray());
                res.ActionText = "Выполнить";
                res.DefaultChecked = true;
            }
            return res;
        }

        public static void PrintReportText(SystemAuditReport rep)
        {
            Console.WriteLine("=== Диагностика " + AppDisplayName + " ===");
            Console.WriteLine("ОС: " + rep.OsName + (rep.IsWindows10 ? "" : " [Внимание: тестировалось только на Windows 10]"));
            Console.WriteLine("Источник: " + rep.SourceRoot);
            Console.WriteLine("Целевая папка: " + rep.TargetDir);
            foreach (ComponentCheckResult c in rep.Components)
            {
                Console.WriteLine(string.Format("[{0}] {1} -> {2} ({3})", c.IsReady ? "OK" : "MISSING", c.Title, c.StatusText, c.ActionText));
            }
        }

        private static string EscJson(string s)
        {
            if (s == null) return "";
            return s.Replace("\\", "\\\\").Replace("\"", "\\\"").Replace("\r", "\\r").Replace("\n", "\\n");
        }

        public static string SerializeReportJson(SystemAuditReport rep)
        {
            StringBuilder sb = new StringBuilder();
            sb.Append("{");
            sb.Append("\"os_name\":\"").Append(EscJson(rep.OsName)).Append("\",");
            sb.Append("\"is_windows10\":").Append(rep.IsWindows10 ? "true" : "false").Append(",");
            sb.Append("\"has_nvidia_gpu\":").Append(rep.HasNvidiaGpu ? "true" : "false").Append(",");
            sb.Append("\"gpu_name\":\"").Append(EscJson(rep.GpuName)).Append("\",");
            sb.Append("\"target_dir\":\"").Append(EscJson(rep.TargetDir)).Append("\",");
            sb.Append("\"components\":[");
            for (int i = 0; i < rep.Components.Count; i++)
            {
                ComponentCheckResult c = rep.Components[i];
                if (i > 0) sb.Append(",");
                sb.Append("{");
                sb.Append("\"key\":\"").Append(EscJson(c.Key)).Append("\",");
                sb.Append("\"title\":\"").Append(EscJson(c.Title)).Append("\",");
                sb.Append("\"ready\":").Append(c.IsReady ? "true" : "false").Append(",");
                sb.Append("\"status\":\"").Append(EscJson(c.StatusText)).Append("\",");
                sb.Append("\"action\":\"").Append(EscJson(c.ActionText)).Append("\"");
                sb.Append("}");
            }
            sb.Append("]}");
            return sb.ToString();
        }

        public static bool RunInstallation(SystemAuditReport rep, List<string> selectedKeys, bool enableAutostart, Action<string> log, Action<int, string> progress)
        {
            string payload = PayloadDir(rep.SourceRoot);
            string target = rep.TargetDir;
            Directory.CreateDirectory(target);
            HashSet<string> todo = new HashSet<string>(selectedKeys);

            try
            {
                progress(5, "Подготовка установки...");
                log("Старт установки " + AppDisplayName + " в: " + target);

                if (!PathsEqual(target, rep.SourceRoot))
                {
                    progress(10, "Копирование файлов NoiraLimai...");
                    CopyCleanAppFiles(rep.SourceRoot, target, log);
                }

                if (todo.Contains("vcpp"))
                {
                    progress(18, "Установка Visual C++ Redistributable x64...");
                    InstallVcRedist(payload, log);
                }

                if (todo.Contains("python"))
                {
                    progress(30, "Установка Python 3.14.0 (64-bit)...");
                    InstallPython314(payload, rep, log);
                }

                string sysPy = !string.IsNullOrEmpty(rep.DetectedPython314Path) ? rep.DetectedPython314Path : rep.DetectedAnyPythonPath;
                if (string.IsNullOrEmpty(sysPy) || !File.Exists(sysPy))
                {
                    CheckPython(rep);
                    sysPy = !string.IsNullOrEmpty(rep.DetectedPython314Path) ? rep.DetectedPython314Path : rep.DetectedAnyPythonPath;
                }
                if (string.IsNullOrEmpty(sysPy) || !File.Exists(sysPy))
                {
                    log("[ОШИБКА] Не удалось найти Python после этапа установки.");
                    return false;
                }

                if (todo.Contains("core_deps"))
                {
                    progress(48, "Настройка .venv и установка зависимостей...");
                    InstallCoreDeps(payload, target, sysPy, rep, log);
                }

                if (todo.Contains("tts_deps"))
                {
                    progress(65, "Установка движка синтеза речи (Coqui XTTS-v2)...");
                    InstallTtsDeps(payload, target, sysPy, rep, log);
                }

                if (todo.Contains("voices"))
                {
                    progress(80, "Установка голосов Ноиры (XTTS-v2 + Silero v4)...");
                    InstallVoices(payload, target, rep, log);
                }

                if (todo.Contains("ffmpeg"))
                {
                    progress(85, "Установка FFmpeg...");
                    InstallFfmpeg(payload, target, log);
                }

                if (todo.Contains("limai_llm"))
                {
                    progress(90, "Установка локальной LLM Limai (Qwen2.5-3B)...");
                    InstallLimaiLlm(payload, target, rep, log);
                }

                if (todo.Contains("post"))
                {
                    progress(94, "Применение патчей, .env и создание ярлыка...");
                    RunPostSetup(target, rep, enableAutostart, log);
                }
                else
                {
                    if (todo.Contains("core_deps"))
                    {
                        string patchScript = Path.Combine(target, "apply_dave_patch.py");
                        string venvPy = Path.Combine(target, ".venv", "Scripts", "python.exe");
                        if (File.Exists(venvPy) && File.Exists(patchScript))
                        {
                            progress(94, "Применение патча DAVE E2EE (discord.py)...");
                            RunExec(venvPy, "\"" + patchScript + "\"", target, log);
                        }
                    }
                    SetAutostart(target, enableAutostart, log);
                    RegisterUninstallEntry(target, log);
                }

                progress(100, "Установка успешно завершена!");
                log("[OK] " + AppDisplayName + " готова к запуску.");
                return true;
            }
            catch (Exception ex)
            {
                log("[ОШИБКА] " + ex.Message);
                return false;
            }
        }

        public static bool RunUninstall(string targetDir, bool keepData, Action<string> log, Action<int, string> progress, out bool needDeferredDelete)
        {
            needDeferredDelete = false;
            if (string.IsNullOrEmpty(targetDir))
            {
                log("[ОШИБКА] Не указан путь удаления.");
                return false;
            }
            string target = Path.GetFullPath(targetDir).TrimEnd('\\', '/');
            if (!Directory.Exists(target))
            {
                log("[ОШИБКА] Папка не найдена: " + target);
                return false;
            }

            // Защита от случайного удаления корня диска или системных папок
            string root = Path.GetPathRoot(target);
            if (!string.IsNullOrEmpty(root) && string.Equals(target + "\\", root, StringComparison.OrdinalIgnoreCase))
            {
                log("[ОШИБКА] Отказ удаления корневого диска: " + target);
                return false;
            }

            string selfExe = "";
            try { selfExe = Path.GetFullPath(Process.GetCurrentProcess().MainModule.FileName); } catch { }
            bool selfInsideTarget = !string.IsNullOrEmpty(selfExe) && IsPathInsideDirectory(selfExe, target);

            try
            {
                progress(10, "Остановка процессов NoiraLimai...");
                log("Старт удаления " + AppDisplayName + " из: " + target);
                log(keepData ? "Режим: сохранить пользовательские данные (data/, .env, scenarios.json, *.session)." : "Режим: полное удаление папки программы и данных.");
                StopProcessesFromDirectory(target, log);

                progress(30, "Удаление ярлыков и записей автозагрузки...");
                RemoveShortcuts(target, log);
                SetAutostart(target, false, log);
                RemoveUninstallRegistryEntry(log);

                progress(55, keepData ? "Удаление файлов программы (данные сохраняются)..." : "Удаление файлов NoiraLimai...");
                if (keepData)
                {
                    DeleteProgramFilesKeepData(target, selfExe, log);
                }
                else
                {
                    if (selfInsideTarget)
                    {
                        DeleteDirectoryContentsExcept(target, selfExe, log);
                        needDeferredDelete = true;
                        log("[OK] Запланировано отложенное самоудаление деинсталлятора после закрытия окна.");
                    }
                    else
                    {
                        Directory.Delete(target, true);
                        log("[OK] Папка полностью удалена: " + target);
                    }
                }

                progress(100, keepData ? "Удаление завершено (личные данные сохранены)." : "NoiraLimai полностью удалена.");
                log("[OK] Операция удаления завершена.");
                return true;
            }
            catch (Exception ex)
            {
                log("[ОШИБКА] " + ex.Message);
                return false;
            }
        }

        private static bool IsPathInsideDirectory(string filePath, string dirPath)
        {
            string f = Path.GetFullPath(filePath);
            string d = Path.GetFullPath(dirPath).TrimEnd('\\', '/') + "\\";
            return f.StartsWith(d, StringComparison.OrdinalIgnoreCase);
        }

        private static void StopProcessesFromDirectory(string targetDir, Action<string> log)
        {
            int curPid = Process.GetCurrentProcess().Id;
            string prefix = Path.GetFullPath(targetDir).TrimEnd('\\', '/') + "\\";
            string[] names = new string[] { "NoiraLimai", "python", "pythonw" };
            foreach (string procName in names)
            {
                Process[] procs;
                try { procs = Process.GetProcessesByName(procName); } catch { continue; }
                foreach (Process p in procs)
                {
                    try
                    {
                        if (p.Id == curPid) continue;
                        string exePath = "";
                        try { exePath = p.MainModule.FileName; } catch { exePath = ""; }
                        if (string.IsNullOrEmpty(exePath)) continue;
                        if (!exePath.StartsWith(prefix, StringComparison.OrdinalIgnoreCase)) continue;
                        log("Остановка процесса: " + p.ProcessName + " (PID " + p.Id + ")");
                        try { p.CloseMainWindow(); } catch { }
                        if (!p.WaitForExit(1500))
                        {
                            p.Kill();
                            p.WaitForExit(2000);
                        }
                    }
                    catch { }
                    finally
                    {
                        try { p.Dispose(); } catch { }
                    }
                }
            }
        }

        private static void RemoveShortcuts(string targetDir, Action<string> log)
        {
            string[] scNames = new string[] { "NoiraLimai v5.0.lnk", "NoiraLimai.lnk" };
            List<string> dirs = new List<string>();
            dirs.Add(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory));
            dirs.Add(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), "Desktop"));
            dirs.Add(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), @"Microsoft\Windows\Start Menu\Programs"));
            dirs.Add(targetDir);

            HashSet<string> removed = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            foreach (string d in dirs)
            {
                if (string.IsNullOrEmpty(d) || !Directory.Exists(d)) continue;
                foreach (string name in scNames)
                {
                    string sc = Path.Combine(d, name);
                    if (File.Exists(sc) && removed.Add(Path.GetFullPath(sc)))
                    {
                        try
                        {
                            File.Delete(sc);
                            log("Удалён ярлык: " + sc);
                        }
                        catch { }
                    }
                }
            }
        }

        private static void RemoveUninstallRegistryEntry(Action<string> log)
        {
            try
            {
                Registry.CurrentUser.DeleteSubKeyTree(UninstallRegistryPath, false);
                if (log != null) log("[OK] Запись в «Установка и удаление программ» удалена.");
            }
            catch { }
        }

        private static void DeleteProgramFilesKeepData(string dir, string selfExe, Action<string> log)
        {
            foreach (string file in Directory.GetFiles(dir))
            {
                string name = Path.GetFileName(file);
                if (!string.IsNullOrEmpty(selfExe) && PathsEqual(file, selfExe)) continue;
                if (IsUserDataFileName(name)) continue;
                try { File.Delete(file); } catch { }
            }
            foreach (string sub in Directory.GetDirectories(dir))
            {
                string name = Path.GetFileName(sub);
                bool keepDir = false;
                foreach (string pd in PreservedDataDirs)
                {
                    if (string.Equals(name, pd, StringComparison.OrdinalIgnoreCase)) { keepDir = true; break; }
                }
                if (keepDir)
                {
                    log("Сохранена папка данных: " + sub);
                    continue;
                }
                if (DirectoryContainsUserData(sub))
                {
                    DeleteProgramFilesKeepData(sub, selfExe, log);
                    TryRemoveEmptyDirectory(sub);
                }
                else
                {
                    try { Directory.Delete(sub, true); } catch { }
                }
            }
        }

        private static bool DirectoryContainsUserData(string dir)
        {
            try
            {
                foreach (string file in Directory.GetFiles(dir))
                {
                    if (IsUserDataFileName(Path.GetFileName(file))) return true;
                }
                foreach (string sub in Directory.GetDirectories(dir))
                {
                    string name = Path.GetFileName(sub);
                    foreach (string pd in PreservedDataDirs)
                    {
                        if (string.Equals(name, pd, StringComparison.OrdinalIgnoreCase)) return true;
                    }
                    if (DirectoryContainsUserData(sub)) return true;
                }
            }
            catch { }
            return false;
        }

        private static void DeleteDirectoryContentsExcept(string dir, string exceptFile, Action<string> log)
        {
            foreach (string file in Directory.GetFiles(dir))
            {
                if (!string.IsNullOrEmpty(exceptFile) && PathsEqual(file, exceptFile)) continue;
                try { File.Delete(file); } catch { }
            }
            foreach (string sub in Directory.GetDirectories(dir))
            {
                try { Directory.Delete(sub, true); } catch { }
            }
        }

        private static void TryRemoveEmptyDirectory(string dir)
        {
            try
            {
                if (Directory.Exists(dir) && Directory.GetFiles(dir).Length == 0 && Directory.GetDirectories(dir).Length == 0)
                {
                    Directory.Delete(dir, false);
                }
            }
            catch { }
        }

        public static void ScheduleDeferredSelfDelete(string targetDir)
        {
            try
            {
                string safe = Path.GetFullPath(targetDir).TrimEnd('\\', '/');
                ProcessStartInfo psi = new ProcessStartInfo("cmd.exe", "/c ping 127.0.0.1 -n 3 > nul & rmdir /s /q \"" + safe + "\"");
                psi.CreateNoWindow = true;
                psi.UseShellExecute = false;
                psi.WindowStyle = ProcessWindowStyle.Hidden;
                Process.Start(psi);
            }
            catch { }
        }

        private static bool PathsEqual(string a, string b)
        {
            return string.Equals(Path.GetFullPath(a).TrimEnd('\\'), Path.GetFullPath(b).TrimEnd('\\'), StringComparison.OrdinalIgnoreCase);
        }

        private static void CopyCleanAppFiles(string src, string dst, Action<string> log)
        {
            string appPayload = Path.Combine(PayloadDir(src), "app");
            string copyFrom = null;
            if (File.Exists(Path.Combine(appPayload, "Assistant", "app.py")))
            {
                copyFrom = appPayload;
            }
            else if (File.Exists(Path.Combine(src, "Assistant", "app.py")))
            {
                copyFrom = src;
            }

            if (string.IsNullOrEmpty(copyFrom))
            {
                if (File.Exists(Path.Combine(dst, "Assistant", "app.py")) && File.Exists(Path.Combine(dst, "requirements.txt")))
                {
                    log("Исходники приложения уже находятся в " + dst);
                    return;
                }
                DownloadAndExtractAppFromGitHub(dst, log);
                return;
            }

            log("Копирование модулей приложения из " + copyFrom);
            CopyDirectoryFiltered(copyFrom, dst, CleanSkipDirs);
        }

        private static void DownloadAndExtractAppFromGitHub(string dst, Action<string> log)
        {
            string tempRoot = Path.Combine(Path.GetTempPath(), "noira_gh_" + Guid.NewGuid().ToString("N").Substring(0, 8));
            string zipPath = Path.Combine(tempRoot, "repo.zip");
            string extractDir = Path.Combine(tempRoot, "extract");
            try
            {
                Directory.CreateDirectory(extractDir);
                log("Локальный payload не найден. Скачивание исходников NoiraLimai с GitHub...");
                DownloadFile(GitHubRepoArchiveUrl, zipPath, log);

                log("Распаковка исходников приложения...");
                int rc = RunExec(
                    "powershell.exe",
                    "-NoProfile -ExecutionPolicy Bypass -Command \"Expand-Archive -LiteralPath '" + zipPath.Replace("'", "''") + "' -DestinationPath '" + extractDir.Replace("'", "''") + "' -Force\"",
                    tempRoot,
                    log
                );
                if (rc != 0)
                {
                    throw new Exception("Не удалось распаковать архив с GitHub (код " + rc + ").");
                }

                string foundRoot = null;
                if (File.Exists(Path.Combine(extractDir, "Assistant", "app.py")))
                {
                    foundRoot = extractDir;
                }
                else
                {
                    foreach (string sub in Directory.GetDirectories(extractDir))
                    {
                        if (File.Exists(Path.Combine(sub, "Assistant", "app.py")))
                        {
                            foundRoot = sub;
                            break;
                        }
                    }
                }
                if (string.IsNullOrEmpty(foundRoot))
                {
                    throw new Exception("В скачанном архиве GitHub не найдена папка Assistant\\app.py.");
                }

                CopyDirectoryFiltered(foundRoot, dst, CleanSkipDirs);
                log("Исходники NoiraLimai успешно загружены с GitHub.");
            }
            finally
            {
                try { if (Directory.Exists(tempRoot)) Directory.Delete(tempRoot, true); } catch { }
            }
        }

        private static void CopyDirectoryFiltered(string srcDir, string dstDir, string[] skipDirs)
        {
            Directory.CreateDirectory(dstDir);
            foreach (string file in Directory.GetFiles(srcDir))
            {
                string name = Path.GetFileName(file);
                if (IsSkippedDataFileName(name)) continue;
                File.Copy(file, Path.Combine(dstDir, name), true);
            }
            foreach (string dir in Directory.GetDirectories(srcDir))
            {
                string name = Path.GetFileName(dir);
                bool blocked = false;
                if (name.StartsWith(".venv", StringComparison.OrdinalIgnoreCase))
                {
                    blocked = true;
                }
                else
                {
                    foreach (string sd in skipDirs)
                    {
                        if (string.Equals(name, sd, StringComparison.OrdinalIgnoreCase)) { blocked = true; break; }
                    }
                }
                if (blocked) continue;
                CopyDirectoryFiltered(dir, Path.Combine(dstDir, name), skipDirs);
            }
        }

        private static void DownloadFile(string url, string dest, Action<string> log)
        {
            Directory.CreateDirectory(Path.GetDirectoryName(dest));
            try { ServicePointManager.SecurityProtocol |= SecurityProtocolType.Tls12; } catch { }
            log("Скачивание: " + url);
            using (WebClient wc = new WebClient())
            {
                wc.Headers.Add("User-Agent", UserAgent);
                wc.DownloadFile(url, dest);
            }
        }

        private static int RunExec(string exe, string args, string workDir, Action<string> log, bool elevate = false)
        {
            ProcessStartInfo psi = new ProcessStartInfo(exe, args);
            psi.WorkingDirectory = string.IsNullOrEmpty(workDir) ? Environment.CurrentDirectory : workDir;
            if (elevate)
            {
                psi.UseShellExecute = true;
                psi.Verb = "runas";
            }
            else
            {
                psi.UseShellExecute = false;
                psi.RedirectStandardOutput = true;
                psi.RedirectStandardError = true;
                psi.CreateNoWindow = true;
            }

            using (Process p = Process.Start(psi))
            {
                if (!elevate)
                {
                    p.OutputDataReceived += delegate(object s, DataReceivedEventArgs e)
                    {
                        if (!string.IsNullOrEmpty(e.Data)) log("  " + e.Data);
                    };
                    p.ErrorDataReceived += delegate(object s, DataReceivedEventArgs e)
                    {
                        if (!string.IsNullOrEmpty(e.Data)) log("  " + e.Data);
                    };
                    p.BeginOutputReadLine();
                    p.BeginErrorReadLine();
                }
                p.WaitForExit();
                return p.ExitCode;
            }
        }

        private static void InstallVcRedist(string payload, Action<string> log)
        {
            string localExe = Path.Combine(payload, "prereqs", "vc_redist.x64.exe");
            if (!File.Exists(localExe))
            {
                localExe = Path.Combine(Path.GetTempPath(), "noira_vc_redist.x64.exe");
                DownloadFile("https://aka.ms/vs/17/release/vc_redist.x64.exe", localExe, log);
            }
            log("Запуск vc_redist.x64.exe (может появиться запрос прав администратора Windows)...");
            int code = RunExec(localExe, "/install /passive /norestart", Path.GetDirectoryName(localExe), log, true);
            if (code == 0 || code == 3010 || code == 1638)
                log("[OK] Visual C++ Redistributable x64 готов (код " + code + ").");
            else
                log("[ПРЕДУПРЕЖДЕНИЕ] vc_redist вернул код " + code + ".");
        }

        private static void InstallPython314(string payload, SystemAuditReport rep, Action<string> log)
        {
            string localPy = Path.Combine(payload, "prereqs", "python-3.14.0-amd64.exe");
            if (!File.Exists(localPy))
            {
                localPy = Path.Combine(Path.GetTempPath(), "python-3.14.0-amd64.exe");
                DownloadFile("https://www.python.org/ftp/python/3.14.0/python-3.14.0-amd64.exe", localPy, log);
            }
            string targetPyDir = @"C:\Python314";
            log("Установка Python 3.14.0 в " + targetPyDir + "...");
            string instArgs = "/quiet InstallAllUsers=0 PrependPath=1 Include_test=0 Include_pip=1 TargetDir=\"" + targetPyDir + "\"";
            int code = RunExec(localPy, instArgs, Path.GetDirectoryName(localPy), log, false);
            if (code != 0)
            {
                log("Повтор установки Python 3.14 в стандартный каталог пользователя...");
                code = RunExec(localPy, "/quiet InstallAllUsers=0 PrependPath=1 Include_test=0 Include_pip=1", Path.GetDirectoryName(localPy), log, false);
            }
            log(code == 0 ? "[OK] Python 3.14.0 установлен." : "[ПРЕДУПРЕЖДЕНИЕ] Установщик Python завершился с кодом " + code);
            CheckPython(rep);
        }

        private static int RunPipWithFallback(string venvPy, string reqFile, string wheelDir, Action<string> log)
        {
            if (Directory.Exists(wheelDir) && Directory.GetFiles(wheelDir, "*.whl").Length > 0)
            {
                log("Установка пакетов из локального оффлайн-кэша (" + wheelDir + ")...");
                int offCode = RunExec(venvPy, "-m pip install --no-index --find-links \"" + wheelDir + "\" -r \"" + reqFile + "\"", Path.GetDirectoryName(reqFile), log);
                if (offCode == 0) return 0;
                log("Часть пакетов не найдена локально, докачиваем недостающее онлайн...");
                int hybridCode = RunExec(venvPy, "-m pip install --find-links \"" + wheelDir + "\" -r \"" + reqFile + "\"", Path.GetDirectoryName(reqFile), log);
                if (hybridCode == 0) return 0;
            }

            int code = RunExec(venvPy, "-m pip install --upgrade pip", Path.GetDirectoryName(reqFile), log);
            code = RunExec(venvPy, "-m pip install -r \"" + reqFile + "\"", Path.GetDirectoryName(reqFile), log);
            if (code != 0)
            {
                log("PyPI недоступен — переключаюсь на зеркало Tsinghua...");
                code = RunExec(venvPy, "-m pip install -r \"" + reqFile + "\" -i https://pypi.tuna.tsinghua.edu.cn/simple/ --trusted-host pypi.tuna.tsinghua.edu.cn", Path.GetDirectoryName(reqFile), log);
            }
            if (code != 0)
            {
                log("Пробую резервное зеркало Tencent Cloud PyPI...");
                code = RunExec(venvPy, "-m pip install -r \"" + reqFile + "\" -i https://mirrors.cloud.tencent.com/pypi/simple/ --trusted-host mirrors.cloud.tencent.com", Path.GetDirectoryName(reqFile), log);
            }
            if (code != 0)
            {
                log("Пробую резервное зеркало Aliyun...");
                code = RunExec(venvPy, "-m pip install -r \"" + reqFile + "\" -i https://mirrors.aliyun.com/pypi/simple/ --trusted-host mirrors.aliyun.com", Path.GetDirectoryName(reqFile), log);
            }
            return code;
        }

        private static void InstallCoreDeps(string payload, string target, string sysPy, SystemAuditReport rep, Action<string> log)
        {
            string venvDir = Path.Combine(target, ".venv");
            string venvPy = Path.Combine(venvDir, "Scripts", "python.exe");
            if (!File.Exists(venvPy))
            {
                log("Создание виртуального окружения .venv...");
                RunExec(sysPy, "-m venv \"" + venvDir + "\"", target, log);
            }
            if (!File.Exists(venvPy)) throw new Exception("Не удалось создать .venv по пути " + venvDir);
            rep.VenvPythonPath = venvPy;

            string reqFile = Path.Combine(target, "requirements.txt");
            string wheelDir = Path.Combine(payload, "wheels");
            int code = RunPipWithFallback(venvPy, reqFile, wheelDir, log);
            if (code != 0) throw new Exception("Ошибка установки зависимостей requirements.txt (код " + code + ")");
            log("[OK] Все основные зависимости установлены.");
        }

        private static void InstallTtsDeps(string payload, string target, string sysPy, SystemAuditReport rep, Action<string> log)
        {
            string ttsReq = Path.Combine(target, "requirements-tts.txt");
            if (!File.Exists(ttsReq))
            {
                log("Пропуск XTTS-окружения: не найден requirements-tts.txt");
                return;
            }
            string ttsVenvDir = Path.Combine(target, ".venv_tts");
            string ttsPy = Path.Combine(ttsVenvDir, "Scripts", "python.exe");
            if (!File.Exists(ttsPy))
            {
                log("Создание изолированного TTS-окружения .venv_tts (для Coqui XTTS-v2)...");
                RunExec(sysPy, "-m venv \"" + ttsVenvDir + "\"", target, log);
            }
            if (!File.Exists(ttsPy)) throw new Exception("Не удалось создать .venv_tts");
            rep.TtsVenvPythonPath = ttsPy;

            string wheelTtsDir = Path.Combine(payload, "wheels_tts");
            int code = RunPipWithFallback(ttsPy, ttsReq, wheelTtsDir, log);
            if (code == 0 && rep.HasNvidiaGpu)
            {
                log("Обнаружена видеокарта " + rep.GpuName + " — проверяем поддержку CUDA для быстрого XTTS-v2...");
                int hasCuda = RunExec(ttsPy, "-c \"import torch, sys; sys.exit(0 if torch.cuda.is_available() else 1)\"", target, log);
                if (hasCuda != 0)
                {
                    log("Доустановка CUDA PyTorch (cu126) для видеокарты NVIDIA...");
                    RunExec(ttsPy, "-m pip install --upgrade torch torchaudio --index-url https://download.pytorch.org/whl/cu126", target, log);
                }
            }
            if (code != 0) log("[ПРЕДУПРЕЖДЕНИЕ] Установка TTS-пакетов завершилась с кодом " + code + " (доступен Edge-TTS/SAPI).");
            else log("[OK] Движок локального синтеза речи XTTS-v2 готов.");
        }

        private static void InstallVoices(string payload, string target, SystemAuditReport rep, Action<string> log)
        {
            string dstXtts = Path.Combine(target, "voices", "xtts_v2");
            string dstSilero = Path.Combine(target, "voices", "silero_v4");
            Directory.CreateDirectory(dstXtts);
            Directory.CreateDirectory(dstSilero);

            string srcXtts = Path.Combine(payload, "voices", "xtts_v2");
            if (!Directory.Exists(srcXtts) && !string.IsNullOrEmpty(rep.ExistingVoicesXttsDir))
                srcXtts = rep.ExistingVoicesXttsDir;

            if (Directory.Exists(srcXtts) && !PathsEqual(srcXtts, dstXtts))
            {
                log("Копирование голосовой модели Ноиры (Coqui XTTS-v2, ~2 ГБ)...");
                foreach (string f in Directory.GetFiles(srcXtts))
                {
                    string name = Path.GetFileName(f);
                    string outF = Path.Combine(dstXtts, name);
                    if (!File.Exists(outF) || new FileInfo(outF).Length != new FileInfo(f).Length)
                    {
                        File.Copy(f, outF, true);
                    }
                }
                rep.ExistingVoicesXttsDir = dstXtts;
            }
            else if (!Directory.Exists(srcXtts) && !File.Exists(Path.Combine(dstXtts, "model.pth")))
            {
                log("Скачивание весов Coqui XTTS-v2 из HuggingFace (coqui/XTTS-v2)...");
                string[] hfFiles = new string[] { "config.json", "vocab.json", "mel_stats.pth", "speakers_xtts.pth", "dvae.pth", "model.pth" };
                foreach (string hf in hfFiles)
                {
                    string url = "https://huggingface.co/coqui/XTTS-v2/resolve/main/" + hf;
                    DownloadFile(url, Path.Combine(dstXtts, hf), log);
                }
                rep.ExistingVoicesXttsDir = dstXtts;
            }

            string srcSilero = Path.Combine(payload, "voices", "silero_v4", "v4_ru.pt");
            if (!File.Exists(srcSilero) && !string.IsNullOrEmpty(rep.ExistingSileroPath))
                srcSilero = rep.ExistingSileroPath;
            string outSilero = Path.Combine(dstSilero, "v4_ru.pt");

            if (File.Exists(srcSilero) && !PathsEqual(srcSilero, outSilero))
            {
                File.Copy(srcSilero, outSilero, true);
                rep.ExistingSileroPath = outSilero;
            }
            else if (!File.Exists(outSilero))
            {
                DownloadFile("https://models.silero.ai/models/tts/ru/v4_ru.pt", outSilero, log);
                rep.ExistingSileroPath = outSilero;
            }
            log("[OK] Голоса Ноиры (XTTS-v2 + Silero v4) установлены.");
        }

        private static string FindInPath(string exeName)
        {
            string pathEnv = Environment.GetEnvironmentVariable("PATH") ?? "";
            foreach (string dir in pathEnv.Split(';'))
            {
                string d = (dir ?? "").Trim().Trim('"');
                if (string.IsNullOrEmpty(d)) continue;
                try
                {
                    string cand = Path.Combine(d, exeName);
                    if (File.Exists(cand)) return cand;
                }
                catch { }
            }
            return null;
        }

        private static void InstallFfmpeg(string payload, string target, Action<string> log)
        {
            string srcFf = Path.Combine(payload, "ffmpeg", "ffmpeg.exe");
            string dstDir = Path.Combine(target, "tools", "ffmpeg");
            Directory.CreateDirectory(dstDir);
            string dstFf = Path.Combine(dstDir, "ffmpeg.exe");
            if (File.Exists(srcFf))
            {
                File.Copy(srcFf, dstFf, true);
                log("[OK] FFmpeg установлен в " + dstDir);
            }
            else
            {
                bool wingetOk = false;
                try
                {
                    if (!string.IsNullOrEmpty(FindInPath("winget.exe")))
                    {
                        log("Локальный ffmpeg.exe не найден — установка через winget...");
                        int rcWg = RunExec("winget", "install --id Gyan.FFmpeg -e --accept-source-agreements --accept-package-agreements", target, log);
                        wingetOk = (rcWg == 0);
                    }
                }
                catch { wingetOk = false; }

                if (!wingetOk || (!File.Exists(dstFf) && string.IsNullOrEmpty(FindInPath("ffmpeg.exe"))))
                {
                    log("Скачивание portable FFmpeg (gyan.dev)...");
                    string tmpFfRoot = Path.Combine(Path.GetTempPath(), "noira_ff_" + Guid.NewGuid().ToString("N").Substring(0, 8));
                    string ffZip = Path.Combine(tmpFfRoot, "ffmpeg.zip");
                    string ffEx = Path.Combine(tmpFfRoot, "extract");
                    try
                    {
                        Directory.CreateDirectory(ffEx);
                        DownloadFile("https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip", ffZip, log);
                        int rcEx = RunExec(
                            "powershell.exe",
                            "-NoProfile -ExecutionPolicy Bypass -Command \"Expand-Archive -LiteralPath '" + ffZip.Replace("'", "''") + "' -DestinationPath '" + ffEx.Replace("'", "''") + "' -Force\"",
                            tmpFfRoot,
                            log
                        );
                        if (rcEx != 0) throw new Exception("Не удалось распаковать FFmpeg (код " + rcEx + ").");
                        string[] foundExes = Directory.GetFiles(ffEx, "ffmpeg.exe", SearchOption.AllDirectories);
                        if (foundExes.Length == 0) throw new Exception("ffmpeg.exe не найден внутри скачанного архива.");
                        File.Copy(foundExes[0], dstFf, true);
                        log("[OK] FFmpeg установлен в " + dstDir);
                    }
                    finally
                    {
                        try { if (Directory.Exists(tmpFfRoot)) Directory.Delete(tmpFfRoot, true); } catch { }
                    }
                }
            }
        }

        private static void InstallLimaiLlm(string payload, string target, SystemAuditReport rep, Action<string> log)
        {
            string venvPy = !string.IsNullOrEmpty(rep.VenvPythonPath) && File.Exists(rep.VenvPythonPath)
                ? rep.VenvPythonPath
                : Path.Combine(target, ".venv", "Scripts", "python.exe");
            if (!File.Exists(venvPy))
            {
                venvPy = !string.IsNullOrEmpty(rep.DetectedPython314Path) ? rep.DetectedPython314Path : rep.DetectedAnyPythonPath;
            }
            if (!string.IsNullOrEmpty(venvPy) && File.Exists(venvPy))
            {
                log("Установка бинарного пакета llama-cpp-python (CUDA / CPU)...");
                int rcPkg = -1;
                string offlineWhlDir = Path.Combine(payload, "wheels_limai");
                if (Directory.Exists(offlineWhlDir) && Directory.GetFiles(offlineWhlDir, "llama_cpp_python*.whl").Length > 0)
                {
                    rcPkg = RunExec(
                        venvPy,
                        "-m pip install --no-index --find-links \"" + offlineWhlDir + "\" llama-cpp-python nvidia-ml-py diskcache typing-extensions jinja2 psutil",
                        target,
                        log
                    );
                    if (rcPkg != 0)
                    {
                        rcPkg = RunExec(
                            venvPy,
                            "-m pip install --no-deps --find-links \"" + offlineWhlDir + "\" llama-cpp-python",
                            target,
                            log
                        );
                    }
                }
                if (rcPkg != 0)
                {
                    foreach (string mirrorArgs in new[] { "", "-i https://pypi.tuna.tsinghua.edu.cn/simple/ --trusted-host pypi.tuna.tsinghua.edu.cn " })
                    {
                        rcPkg = RunExec(
                            venvPy,
                            "-m pip install --only-binary=llama-cpp-python --prefer-binary " + mirrorArgs + "--extra-index-url https://abetlen.github.io/llama-cpp-python/whl/cpu llama-cpp-python==0.3.21 nvidia-ml-py psutil",
                            target,
                            log
                        );
                        if (rcPkg == 0) break;
                    }
                }
                if (rcPkg != 0)
                {
                    throw new Exception("Не удалось установить бинарный пакет llama-cpp-python (проверьте интернет-соединение).");
                }
            }

            string modelsDir = Path.Combine(target, "models", "limai");
            Directory.CreateDirectory(modelsDir);
            string[] existingGgufs = Directory.GetFiles(modelsDir, "*.gguf", SearchOption.TopDirectoryOnly);
            bool hasGguf = existingGgufs.Length > 0 && new FileInfo(existingGgufs[0]).Length > 50L * 1024L * 1024L;
            string modelFile = "qwen2.5-3b-instruct-q4_k_m.gguf";
            string dstModel = Path.Combine(modelsDir, modelFile);
            string payloadModel = Path.Combine(payload, "limai", modelFile);

            if (!hasGguf)
            {
                if (File.Exists(payloadModel))
                {
                    log("Копирование модели Qwen2.5-3B из локального payload...");
                    File.Copy(payloadModel, dstModel, true);
                }
                else
                {
                    log("Загрузка Qwen2.5-3B-Instruct Q4_K_M (~1.95 ГБ)...");
                    DownloadFile(
                        "https://huggingface.co/Qwen/Qwen2.5-3B-Instruct-GGUF/resolve/main/qwen2.5-3b-instruct-q4_k_m.gguf?download=true",
                        dstModel,
                        log
                    );
                }
            }
            else
            {
                log("[OK] Локальная GGUF-модель уже найдена: " + existingGgufs[0]);
            }
            log("[OK] Локальная LLM Limai установлена в " + modelsDir);
        }

        private static void RunPostSetup(string target, SystemAuditReport rep, bool enableAutostart, Action<string> log)
        {
            string py = !string.IsNullOrEmpty(rep.VenvPythonPath) && File.Exists(rep.VenvPythonPath)
                ? rep.VenvPythonPath
                : (!string.IsNullOrEmpty(rep.DetectedPython314Path) ? rep.DetectedPython314Path : rep.DetectedAnyPythonPath);

            string assistantDir = Path.Combine(target, "Assistant");
            string launcherExe = Path.Combine(assistantDir, "NoiraLimai.exe");
            string launcherCs = Path.Combine(assistantDir, "NoiraLimai_Launcher.cs");
            string cscExe = @"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe";
            if (!File.Exists(launcherExe) && File.Exists(launcherCs) && File.Exists(cscExe))
            {
                log("Компиляция лаунчера Assistant\\NoiraLimai.exe...");
                string icoPath = Path.Combine(assistantDir, "nl_assistant.ico");
                string manifestPath = Path.Combine(assistantDir, "NoiraLimai_Launcher.manifest");
                StringBuilder cscArgs = new StringBuilder();
                cscArgs.Append("/nologo /target:winexe /platform:x64 /optimize+");
                if (File.Exists(icoPath)) cscArgs.Append(" \"/win32icon:" + icoPath + "\"");
                if (File.Exists(manifestPath)) cscArgs.Append(" \"/win32manifest:" + manifestPath + "\"");
                cscArgs.Append(" \"/out:" + launcherExe + "\"");
                cscArgs.Append(" /reference:System.Windows.Forms.dll /reference:System.Drawing.dll /reference:System.dll");
                cscArgs.Append(" \"" + launcherCs + "\"");
                int rcCsc = RunExec(cscExe, cscArgs.ToString(), assistantDir, log);
                if (rcCsc == 0 && File.Exists(launcherExe))
                    log("[OK] Лаунчер NoiraLimai.exe успешно собран.");
                else
                    log("[ПРЕДУПРЕЖДЕНИЕ] Не удалось собрать NoiraLimai.exe (код " + rcCsc + ").");
            }

            string patchScript = Path.Combine(target, "apply_dave_patch.py");
            if (!string.IsNullOrEmpty(py) && File.Exists(patchScript))
            {
                log("Применение патча DAVE E2EE (discord.py)...");
                RunExec(py, "\"" + patchScript + "\"", target, log);
            }

            string envFile = Path.Combine(target, ".env");
            string envExample = Path.Combine(target, ".env.example");
            if (!File.Exists(envFile) && File.Exists(envExample))
            {
                string text = File.ReadAllText(envExample, Encoding.UTF8);
                if (!string.IsNullOrEmpty(rep.ExistingVoicesXttsDir) && Directory.Exists(rep.ExistingVoicesXttsDir))
                {
                    text = Regex.Replace(text, @"^NOIRA_XTTS_MODEL_DIR=.*$", "NOIRA_XTTS_MODEL_DIR=" + rep.ExistingVoicesXttsDir, RegexOptions.Multiline);
                }
                if (!string.IsNullOrEmpty(rep.TtsVenvPythonPath) && File.Exists(rep.TtsVenvPythonPath))
                {
                    text = Regex.Replace(text, @"^NOIRA_XTTS_PYTHON=.*$", "NOIRA_XTTS_PYTHON=" + rep.TtsVenvPythonPath, RegexOptions.Multiline);
                }
                File.WriteAllText(envFile, text, new UTF8Encoding(false));
                log("[OK] Создан .env на основе .env.example.");
            }

            string scScript = Path.Combine(target, "Assistant", "create_desktop_shortcut.py");
            if (!string.IsNullOrEmpty(py) && File.Exists(scScript))
            {
                log("Создание ярлыка NoiraLimai v5.0 на рабочем столе и в меню «Пуск»...");
                RunExec(py, "\"" + scScript + "\"", Path.Combine(target, "Assistant"), log);
            }

            SetAutostart(target, enableAutostart, log);
            RegisterUninstallEntry(target, log);
        }
    }

    // =========================================================================
    // OLED v5.0 Theme (строго по DESIGN_SYSTEM.md: без градиентов и эмодзи)
    // =========================================================================
    static class NoiraTheme
    {
        public static readonly Color BgBlack = Color.FromArgb(0, 0, 0);              // #000000
        public static readonly Color BgChrome = Color.FromArgb(5, 5, 7);             // #050507
        public static readonly Color BgCard = Color.FromArgb(11, 11, 14);            // #0B0B0E
        public static readonly Color BgCardHover = Color.FromArgb(18, 18, 23);       // #121217
        public static readonly Color Border = Color.FromArgb(24, 24, 29);            // #18181D
        public static readonly Color BorderHover = Color.FromArgb(38, 38, 48);       // #262630

        public static readonly Color Accent = Color.FromArgb(124, 58, 237);          // #7C3AED
        public static readonly Color AccentHover = Color.FromArgb(139, 92, 246);     // #8B5CF6
        public static readonly Color AccentPressed = Color.FromArgb(109, 40, 217);   // #6D28D9
        public static readonly Color AccentTint = Color.FromArgb(23, 16, 38);        // #171026
        public static readonly Color AccentBorder = Color.FromArgb(76, 36, 138);

        public static readonly Color Success = Color.FromArgb(34, 197, 94);          // #22C55E
        public static readonly Color SuccessTint = Color.FromArgb(10, 24, 15);
        public static readonly Color SuccessBorder = Color.FromArgb(22, 83, 45);

        public static readonly Color Warning = Color.FromArgb(245, 158, 11);         // #F59E0B
        public static readonly Color WarningTint = Color.FromArgb(28, 20, 8);
        public static readonly Color WarningBorder = Color.FromArgb(92, 61, 14);

        public static readonly Color Danger = Color.FromArgb(220, 38, 38);           // #DC2626
        public static readonly Color DangerHover = Color.FromArgb(239, 68, 68);      // #EF4444
        public static readonly Color DangerPressed = Color.FromArgb(185, 28, 28);    // #B91C1C
        public static readonly Color DangerTint = Color.FromArgb(28, 11, 11);
        public static readonly Color DangerBorder = Color.FromArgb(88, 26, 26);

        public static readonly Color TextPrimary = Color.FromArgb(244, 244, 245);    // #F4F4F5
        public static readonly Color TextSecondary = Color.FromArgb(113, 113, 122);  // #71717A
        public static readonly Color TextMuted = Color.FromArgb(82, 82, 91);         // #52525B
        public static readonly Color LogText = Color.FromArgb(161, 161, 170);        // #A1A1AA
        public static readonly Color ScrollThumb = Color.FromArgb(39, 39, 42);       // #27272A
        public static readonly Color ScrollThumbHover = Color.FromArgb(63, 63, 70);  // #3F3F46

        public static GraphicsPath RoundedRect(Rectangle bounds, int radius)
        {
            GraphicsPath path = new GraphicsPath();
            int d = radius * 2;
            if (radius <= 0 || bounds.Width < d || bounds.Height < d)
            {
                path.AddRectangle(bounds);
                return path;
            }
            path.AddArc(bounds.X, bounds.Y, d, d, 180, 90);
            path.AddArc(bounds.Right - d, bounds.Y, d, d, 270, 90);
            path.AddArc(bounds.Right - d, bounds.Bottom - d, d, d, 0, 90);
            path.AddArc(bounds.X, bounds.Bottom - d, d, d, 90, 90);
            path.CloseFigure();
            return path;
        }

        public static void DrawNoiraLogo(Graphics g, Rectangle bounds)
        {
            g.SmoothingMode = SmoothingMode.AntiAlias;
            float cx = bounds.X + bounds.Width / 2f;
            float cy = bounds.Y + bounds.Height / 2f;
            float r = Math.Min(bounds.Width, bounds.Height) * 0.24f;
            float rx = r * 2.05f;
            float ry = r * 0.62f;

            GraphicsState st = g.Save();
            g.TranslateTransform(cx, cy);
            g.RotateTransform(-26f);
            using (Pen backRing = new Pen(Color.FromArgb(110, 139, 92, 246), Math.Max(1.4f, r * 0.16f)))
            {
                g.DrawArc(backRing, -rx, -ry, rx * 2f, ry * 2f, 180f, 180f);
            }
            g.Restore(st);

            using (SolidBrush halo = new SolidBrush(Color.FromArgb(40, 124, 58, 237)))
            {
                g.FillEllipse(halo, cx - r * 1.45f, cy - r * 1.45f, r * 2.9f, r * 2.9f);
            }
            using (SolidBrush core = new SolidBrush(Color.Black))
            {
                g.FillEllipse(core, cx - r, cy - r, r * 2f, r * 2f);
            }
            using (Pen photon = new Pen(AccentHover, Math.Max(1.2f, r * 0.13f)))
            {
                g.DrawEllipse(photon, cx - r, cy - r, r * 2f, r * 2f);
            }

            st = g.Save();
            g.TranslateTransform(cx, cy);
            g.RotateTransform(-26f);
            using (Pen frontGlow = new Pen(Color.FromArgb(95, 139, 92, 246), Math.Max(2.2f, r * 0.26f)))
            {
                g.DrawArc(frontGlow, -rx, -ry, rx * 2f, ry * 2f, 0f, 180f);
            }
            using (Pen frontRing = new Pen(Color.FromArgb(221, 214, 254), Math.Max(1.2f, r * 0.13f)))
            {
                g.DrawArc(frontRing, -rx, -ry, rx * 2f, ry * 2f, 0f, 180f);
            }
            g.Restore(st);
        }

        public static void DrawCheckmark(Graphics g, float x, float y, float size, Color color, float stroke)
        {
            using (Pen p = new Pen(color, stroke))
            {
                p.StartCap = LineCap.Round;
                p.EndCap = LineCap.Round;
                p.LineJoin = LineJoin.Round;
                g.DrawLines(p, new PointF[]
                {
                    new PointF(x, y + size * 0.52f),
                    new PointF(x + size * 0.36f, y + size * 0.88f),
                    new PointF(x + size, y + size * 0.12f)
                });
            }
        }

        public static void DrawCross(Graphics g, float cx, float cy, float half, Color color, float stroke)
        {
            using (Pen p = new Pen(color, stroke))
            {
                p.StartCap = LineCap.Round;
                p.EndCap = LineCap.Round;
                g.DrawLine(p, cx - half, cy - half, cx + half, cy + half);
                g.DrawLine(p, cx + half, cy - half, cx - half, cy + half);
            }
        }

        public static void DrawTrashIcon(Graphics g, RectangleF r, Color color, float stroke)
        {
            using (Pen p = new Pen(color, stroke))
            {
                p.StartCap = LineCap.Round;
                p.EndCap = LineCap.Round;
                p.LineJoin = LineJoin.Round;
                float top = r.Y + r.Height * 0.24f;
                g.DrawLine(p, r.X + r.Width * 0.14f, top, r.Right - r.Width * 0.14f, top);
                g.DrawRectangle(p, r.X + r.Width * 0.35f, r.Y + r.Height * 0.08f, r.Width * 0.30f, r.Height * 0.16f);
                g.DrawRectangle(p, r.X + r.Width * 0.24f, top, r.Width * 0.52f, r.Height * 0.64f);
                g.DrawLine(p, r.X + r.Width * 0.42f, top + r.Height * 0.16f, r.X + r.Width * 0.42f, r.Bottom - r.Height * 0.24f);
                g.DrawLine(p, r.X + r.Width * 0.58f, top + r.Height * 0.16f, r.X + r.Width * 0.58f, r.Bottom - r.Height * 0.24f);
            }
        }
    }

    public enum NoiraBtnStyle { Primary, Success, Danger, DangerGhost, Secondary, TitleMin, TitleClose }

    public class NoiraButton : Control
    {
        private bool _hover;
        private bool _pressed;
        private NoiraBtnStyle _style;
        private int _radius = 8;

        public NoiraButton(string text, NoiraBtnStyle style, int radius)
        {
            this.Text = text;
            _style = style;
            _radius = radius;
            this.SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer | ControlStyles.ResizeRedraw, true);
            this.Cursor = Cursors.Hand;
            this.ForeColor = NoiraTheme.TextPrimary;
            bool bold = (style == NoiraBtnStyle.Primary || style == NoiraBtnStyle.Success || style == NoiraBtnStyle.Danger);
            this.Font = new Font("Segoe UI", style == NoiraBtnStyle.DangerGhost ? 8.3f : 9.0f, bold ? FontStyle.Bold : FontStyle.Regular);
        }

        public NoiraBtnStyle BtnStyle
        {
            get { return _style; }
            set { _style = value; Invalidate(); }
        }

        protected override void OnTextChanged(EventArgs e) { base.OnTextChanged(e); Invalidate(); }
        protected override void OnEnabledChanged(EventArgs e) { base.OnEnabledChanged(e); Invalidate(); }
        protected override void OnMouseEnter(EventArgs e) { base.OnMouseEnter(e); _hover = true; Invalidate(); }
        protected override void OnMouseLeave(EventArgs e) { base.OnMouseLeave(e); _hover = false; _pressed = false; Invalidate(); }
        protected override void OnMouseDown(MouseEventArgs e) { base.OnMouseDown(e); if (e.Button == MouseButtons.Left) { _pressed = true; Invalidate(); } }
        protected override void OnMouseUp(MouseEventArgs e) { base.OnMouseUp(e); _pressed = false; Invalidate(); }

        protected override void OnPaint(PaintEventArgs e)
        {
            Graphics g = e.Graphics;
            g.SmoothingMode = SmoothingMode.AntiAlias;
            g.TextRenderingHint = TextRenderingHint.ClearTypeGridFit;
            Color clearBg = this.Parent != null ? this.Parent.BackColor : NoiraTheme.BgBlack;

            if (_style == NoiraBtnStyle.TitleMin || _style == NoiraBtnStyle.TitleClose)
            {
                Color bg = NoiraTheme.BgChrome;
                Color fg = NoiraTheme.TextSecondary;
                if (_hover)
                {
                    bg = _style == NoiraBtnStyle.TitleClose ? NoiraTheme.Danger : NoiraTheme.BgCardHover;
                    fg = Color.White;
                }
                using (SolidBrush br = new SolidBrush(bg)) g.FillRectangle(br, this.ClientRectangle);
                float cx = this.Width / 2f;
                float cy = this.Height / 2f;
                if (_style == NoiraBtnStyle.TitleMin)
                {
                    using (Pen p = new Pen(fg, 1.4f)) g.DrawLine(p, cx - 5f, cy + 1f, cx + 5f, cy + 1f);
                }
                else
                {
                    NoiraTheme.DrawCross(g, cx, cy, 4.5f, fg, 1.5f);
                }
                return;
            }

            using (SolidBrush clr = new SolidBrush(clearBg)) g.FillRectangle(clr, this.ClientRectangle);
            Rectangle rc = new Rectangle(0, 0, Math.Max(1, this.Width - 1), Math.Max(1, this.Height - 1));

            using (GraphicsPath path = NoiraTheme.RoundedRect(rc, _radius))
            {
                if (!this.Enabled)
                {
                    using (SolidBrush disBr = new SolidBrush(NoiraTheme.BgCard)) g.FillPath(disBr, path);
                    using (Pen disPen = new Pen(NoiraTheme.Border, 1f)) g.DrawPath(disPen, path);
                    TextRenderer.DrawText(g, this.Text, this.Font, rc, NoiraTheme.TextMuted, TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter);
                    return;
                }

                if (_style == NoiraBtnStyle.Primary)
                {
                    Color bg = _pressed ? NoiraTheme.AccentPressed : (_hover ? NoiraTheme.AccentHover : NoiraTheme.Accent);
                    using (SolidBrush sb = new SolidBrush(bg)) g.FillPath(sb, path);
                    TextRenderer.DrawText(g, this.Text, this.Font, rc, Color.White, TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter);
                }
                else if (_style == NoiraBtnStyle.Success)
                {
                    Color bg = _pressed ? Color.FromArgb(21, 128, 61) : (_hover ? Color.FromArgb(34, 197, 94) : Color.FromArgb(22, 163, 74));
                    using (SolidBrush sb = new SolidBrush(bg)) g.FillPath(sb, path);
                    TextRenderer.DrawText(g, this.Text, this.Font, rc, Color.White, TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter);
                }
                else if (_style == NoiraBtnStyle.Danger)
                {
                    Color bg = _pressed ? NoiraTheme.DangerPressed : (_hover ? NoiraTheme.DangerHover : NoiraTheme.Danger);
                    using (SolidBrush sb = new SolidBrush(bg)) g.FillPath(sb, path);
                    TextRenderer.DrawText(g, this.Text, this.Font, rc, Color.White, TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter);
                }
                else if (_style == NoiraBtnStyle.DangerGhost)
                {
                    bool isBack = (this.Text == "Назад");
                    Color bg = isBack ? (_hover ? NoiraTheme.BgCardHover : NoiraTheme.BgChrome) : (_hover ? NoiraTheme.DangerTint : NoiraTheme.BgChrome);
                    Color bd = isBack ? (_hover ? NoiraTheme.BorderHover : NoiraTheme.Border) : (_hover ? NoiraTheme.DangerBorder : NoiraTheme.Border);
                    Color fg = isBack ? (_hover ? Color.White : NoiraTheme.TextSecondary) : (_hover ? NoiraTheme.DangerHover : NoiraTheme.TextSecondary);
                    using (SolidBrush sb = new SolidBrush(bg)) g.FillPath(sb, path);
                    using (Pen pen = new Pen(bd, 1f)) g.DrawPath(pen, path);
                    if (isBack)
                    {
                        using (Pen ap = new Pen(fg, 1.5f))
                        {
                            ap.StartCap = LineCap.Round;
                            ap.EndCap = LineCap.Round;
                            ap.LineJoin = LineJoin.Round;
                            float cy = this.Height / 2f;
                            g.DrawLines(ap, new PointF[] { new PointF(17f, cy - 4f), new PointF(12.5f, cy), new PointF(17f, cy + 4f) });
                        }
                    }
                    else
                    {
                        NoiraTheme.DrawTrashIcon(g, new RectangleF(10f, (this.Height - 13f) / 2f, 13f, 13f), fg, 1.3f);
                    }
                    Rectangle txtRc = new Rectangle(25, 0, Math.Max(10, this.Width - 31), this.Height);
                    TextRenderer.DrawText(g, this.Text, this.Font, txtRc, fg, TextFormatFlags.Left | TextFormatFlags.VerticalCenter);
                }
                else
                {
                    Color bg = _pressed ? NoiraTheme.Border : (_hover ? NoiraTheme.BgCardHover : NoiraTheme.BgCard);
                    Color bd = _hover ? NoiraTheme.BorderHover : NoiraTheme.Border;
                    using (SolidBrush sb = new SolidBrush(bg)) g.FillPath(sb, path);
                    using (Pen pen = new Pen(bd, 1f)) g.DrawPath(pen, path);
                    TextRenderer.DrawText(g, this.Text, this.Font, rc, _hover ? Color.White : NoiraTheme.TextPrimary, TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter);
                }
            }
        }
    }

    public class NoiraCheckBox : Control
    {
        private bool _checked;
        private bool _hover;
        private bool _dangerAccent;
        private string _subtitle;
        public event EventHandler CheckedChanged;

        public NoiraCheckBox(string text, bool initialChecked, string subtitle = null)
        {
            this.Text = text;
            _subtitle = subtitle;
            _checked = initialChecked;
            this.SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer | ControlStyles.ResizeRedraw, true);
            this.Cursor = Cursors.Hand;
            this.Font = new Font("Segoe UI", 8.8f);
            this.BackColor = NoiraTheme.BgChrome;
        }

        public bool Checked
        {
            get { return _checked; }
            set { if (_checked != value) { _checked = value; Invalidate(); } }
        }

        public bool DangerAccent
        {
            get { return _dangerAccent; }
            set { _dangerAccent = value; Invalidate(); }
        }

        protected override void OnMouseEnter(EventArgs e) { base.OnMouseEnter(e); _hover = true; Invalidate(); }
        protected override void OnMouseLeave(EventArgs e) { base.OnMouseLeave(e); _hover = false; Invalidate(); }
        protected override void OnMouseClick(MouseEventArgs e)
        {
            base.OnMouseClick(e);
            if (!this.Enabled) return;
            _checked = !_checked;
            Invalidate();
            if (CheckedChanged != null) CheckedChanged(this, EventArgs.Empty);
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            Graphics g = e.Graphics;
            g.SmoothingMode = SmoothingMode.AntiAlias;
            g.TextRenderingHint = TextRenderingHint.ClearTypeGridFit;
            Color clearBg = this.BackColor;
            using (SolidBrush clr = new SolidBrush(clearBg)) g.FillRectangle(clr, this.ClientRectangle);

            int boxSize = 16;
            int boxY = string.IsNullOrEmpty(_subtitle) ? (this.Height - boxSize) / 2 : 5;
            Rectangle boxRc = new Rectangle(0, boxY, boxSize, boxSize);
            using (GraphicsPath bp = NoiraTheme.RoundedRect(boxRc, 4))
            {
                if (_checked)
                {
                    Color fill = _dangerAccent ? NoiraTheme.Danger : NoiraTheme.Accent;
                    using (SolidBrush sb = new SolidBrush(fill)) g.FillPath(sb, bp);
                    NoiraTheme.DrawCheckmark(g, boxRc.X + 3.5f, boxRc.Y + 3.5f, 9f, Color.White, 1.8f);
                }
                else
                {
                    using (SolidBrush ub = new SolidBrush(NoiraTheme.BgBlack)) g.FillPath(ub, bp);
                    using (Pen up = new Pen(_hover ? NoiraTheme.AccentHover : NoiraTheme.BorderHover, 1.2f)) g.DrawPath(up, bp);
                }
            }

            int textX = boxSize + 9;
            if (string.IsNullOrEmpty(_subtitle))
            {
                Rectangle tr = new Rectangle(textX, 0, Math.Max(10, this.Width - textX), this.Height);
                TextRenderer.DrawText(g, this.Text, this.Font, tr, this.Enabled ? NoiraTheme.TextPrimary : NoiraTheme.TextMuted, TextFormatFlags.Left | TextFormatFlags.VerticalCenter | TextFormatFlags.EndEllipsis);
            }
            else
            {
                Rectangle tr = new Rectangle(textX, 2, Math.Max(10, this.Width - textX), 20);
                Rectangle sr = new Rectangle(textX, 22, Math.Max(10, this.Width - textX), 18);
                using (Font tf = new Font("Segoe UI", 9.1f, FontStyle.Bold))
                using (Font sf = new Font("Segoe UI", 8.1f, FontStyle.Regular))
                {
                    TextRenderer.DrawText(g, this.Text, tf, tr, NoiraTheme.TextPrimary, TextFormatFlags.Left | TextFormatFlags.VerticalCenter | TextFormatFlags.EndEllipsis);
                    TextRenderer.DrawText(g, _subtitle, sf, sr, NoiraTheme.TextSecondary, TextFormatFlags.Left | TextFormatFlags.VerticalCenter | TextFormatFlags.EndEllipsis);
                }
            }
        }
    }

    public class NoiraProgressBar : Control
    {
        private int _value;
        private Color _fillColor = NoiraTheme.Accent;

        public NoiraProgressBar()
        {
            this.SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer | ControlStyles.ResizeRedraw, true);
            this.Height = 6;
        }

        public int Value
        {
            get { return _value; }
            set { _value = Math.Max(0, Math.Min(100, value)); Invalidate(); }
        }

        public Color FillColor
        {
            get { return _fillColor; }
            set { _fillColor = value; Invalidate(); }
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            Graphics g = e.Graphics;
            g.SmoothingMode = SmoothingMode.AntiAlias;
            Color clearBg = this.Parent != null ? this.Parent.BackColor : NoiraTheme.BgBlack;
            using (SolidBrush bgClear = new SolidBrush(clearBg)) g.FillRectangle(bgClear, this.ClientRectangle);

            Rectangle track = new Rectangle(0, 0, Math.Max(4, this.Width - 1), Math.Max(4, this.Height - 1));
            int rad = Math.Max(2, track.Height / 2);
            using (GraphicsPath tPath = NoiraTheme.RoundedRect(track, rad))
            {
                using (SolidBrush trBr = new SolidBrush(NoiraTheme.BgCard)) g.FillPath(trBr, tPath);
                using (Pen bdPen = new Pen(NoiraTheme.Border, 1f)) g.DrawPath(bdPen, tPath);
            }
            if (_value > 0)
            {
                int fillW = Math.Max(rad * 2 + 1, (int)Math.Round((this.Width - 1) * (_value / 100.0)));
                fillW = Math.Min(this.Width - 1, fillW);
                Rectangle chunk = new Rectangle(0, 0, fillW, Math.Max(4, this.Height - 1));
                using (GraphicsPath cPath = NoiraTheme.RoundedRect(chunk, rad))
                using (SolidBrush sb = new SolidBrush(_fillColor))
                {
                    g.FillPath(sb, cPath);
                }
            }
        }
    }

    public class NoiraLogBox : Control
    {
        private readonly List<string> _lines = new List<string>();
        private int _scrollOffset;
        private bool _hoverThumb;
        private bool _dragging;
        private int _dragOffsetY;
        private readonly Font _mono = new Font("Consolas", 8.2f);
        private const int LineHeight = 16;
        private const int PadX = 12;
        private const int PadY = 8;

        public NoiraLogBox()
        {
            this.SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer | ControlStyles.ResizeRedraw, true);
            this.BackColor = NoiraTheme.BgChrome;
        }

        public void AppendLine(string line)
        {
            _lines.Add(line ?? "");
            if (_lines.Count > 500) _lines.RemoveAt(0);
            int maxOff = MaxScrollOffset();
            _scrollOffset = maxOff;
            Invalidate();
        }

        public void ClearLines()
        {
            _lines.Clear();
            _scrollOffset = 0;
            Invalidate();
        }

        private int VisibleLineCount()
        {
            return Math.Max(1, (this.Height - PadY * 2) / LineHeight);
        }

        private int MaxScrollOffset()
        {
            return Math.Max(0, _lines.Count - VisibleLineCount());
        }

        private Rectangle ThumbRect()
        {
            int maxOff = MaxScrollOffset();
            if (maxOff <= 0) return Rectangle.Empty;
            int trackH = Math.Max(10, this.Height - 12);
            int thumbH = Math.Max(20, (int)Math.Round(trackH * ((double)VisibleLineCount() / Math.Max(1, _lines.Count))));
            int y = 6 + (int)Math.Round((trackH - thumbH) * ((double)_scrollOffset / Math.Max(1, maxOff)));
            return new Rectangle(this.Width - 9, y, 5, thumbH);
        }

        protected override void OnMouseWheel(MouseEventArgs e)
        {
            base.OnMouseWheel(e);
            int delta = e.Delta > 0 ? -2 : 2;
            _scrollOffset = Math.Max(0, Math.Min(MaxScrollOffset(), _scrollOffset + delta));
            Invalidate();
        }

        protected override void OnMouseDown(MouseEventArgs e)
        {
            base.OnMouseDown(e);
            Rectangle tr = ThumbRect();
            if (!tr.IsEmpty && tr.Contains(e.Location))
            {
                _dragging = true;
                _dragOffsetY = e.Y - tr.Y;
            }
        }

        protected override void OnMouseMove(MouseEventArgs e)
        {
            base.OnMouseMove(e);
            Rectangle tr = ThumbRect();
            bool hov = !tr.IsEmpty && tr.Contains(e.Location);
            if (hov != _hoverThumb) { _hoverThumb = hov; Invalidate(); }
            if (_dragging)
            {
                int trackH = Math.Max(1, this.Height - 12 - tr.Height);
                int ny = Math.Max(0, Math.Min(trackH, e.Y - _dragOffsetY - 6));
                _scrollOffset = (int)Math.Round(MaxScrollOffset() * ((double)ny / trackH));
                Invalidate();
            }
        }

        protected override void OnMouseUp(MouseEventArgs e)
        {
            base.OnMouseUp(e);
            _dragging = false;
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            Graphics g = e.Graphics;
            g.SmoothingMode = SmoothingMode.AntiAlias;
            g.TextRenderingHint = TextRenderingHint.ClearTypeGridFit;
            Color clearBg = this.Parent != null ? this.Parent.BackColor : NoiraTheme.BgBlack;
            using (SolidBrush clr = new SolidBrush(clearBg)) g.FillRectangle(clr, this.ClientRectangle);

            Rectangle rc = new Rectangle(0, 0, Math.Max(1, this.Width - 1), Math.Max(1, this.Height - 1));
            using (GraphicsPath gp = NoiraTheme.RoundedRect(rc, 10))
            {
                using (SolidBrush sb = new SolidBrush(NoiraTheme.BgChrome)) g.FillPath(sb, gp);
                using (Pen pen = new Pen(NoiraTheme.Border, 1f)) g.DrawPath(pen, gp);
            }

            int vis = VisibleLineCount();
            int start = Math.Max(0, Math.Min(_scrollOffset, MaxScrollOffset()));
            int y = PadY;
            for (int i = start; i < _lines.Count && i < start + vis; i++)
            {
                string ln = _lines[i];
                Color fg = NoiraTheme.LogText;
                if (ln.Contains("[OK]")) fg = NoiraTheme.Success;
                else if (ln.Contains("[ОШИБКА]") || ln.Contains("[КРИТИЧЕСКАЯ")) fg = NoiraTheme.DangerHover;
                else if (ln.Contains("[ПРЕДУПРЕЖДЕНИЕ]")) fg = NoiraTheme.Warning;
                Rectangle tr = new Rectangle(PadX, y, Math.Max(20, this.Width - PadX * 2 - 12), LineHeight);
                TextRenderer.DrawText(g, ln, _mono, tr, fg, TextFormatFlags.Left | TextFormatFlags.VerticalCenter | TextFormatFlags.EndEllipsis | TextFormatFlags.NoPrefix);
                y += LineHeight;
            }

            Rectangle thumb = ThumbRect();
            if (!thumb.IsEmpty)
            {
                using (GraphicsPath tp = NoiraTheme.RoundedRect(thumb, 2))
                using (SolidBrush tb = new SolidBrush((_hoverThumb || _dragging) ? NoiraTheme.ScrollThumbHover : NoiraTheme.ScrollThumb))
                {
                    g.FillPath(tb, tp);
                }
            }
        }
    }

    public class NoiraComponentCard : Control
    {
        private readonly ComponentCheckResult _comp;
        private bool _checked;
        private bool _hover;
        public event EventHandler CheckedChanged;

        public NoiraComponentCard(ComponentCheckResult comp)
        {
            _comp = comp;
            _checked = comp.DefaultChecked;
            this.SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer | ControlStyles.ResizeRedraw, true);
            this.Cursor = Cursors.Hand;
            this.Height = 44;
            this.Font = new Font("Segoe UI", 9.0f);
        }

        public string Key { get { return _comp.Key; } }
        public bool Checked
        {
            get { return _checked; }
            set { if (_checked != value) { _checked = value; Invalidate(); } }
        }

        protected override void OnMouseEnter(EventArgs e) { base.OnMouseEnter(e); _hover = true; Invalidate(); }
        protected override void OnMouseLeave(EventArgs e) { base.OnMouseLeave(e); _hover = false; Invalidate(); }
        protected override void OnMouseClick(MouseEventArgs e)
        {
            base.OnMouseClick(e);
            if (!this.Enabled) return;
            _checked = !_checked;
            Invalidate();
            if (CheckedChanged != null) CheckedChanged(this, EventArgs.Empty);
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            Graphics g = e.Graphics;
            g.SmoothingMode = SmoothingMode.AntiAlias;
            g.TextRenderingHint = TextRenderingHint.ClearTypeGridFit;
            using (SolidBrush clr = new SolidBrush(NoiraTheme.BgBlack)) g.FillRectangle(clr, this.ClientRectangle);

            Rectangle rc = new Rectangle(0, 0, Math.Max(10, this.Width - 1), Math.Max(10, this.Height - 1));
            Color bg = _hover ? NoiraTheme.BgCardHover : NoiraTheme.BgCard;
            Color bd = _checked ? NoiraTheme.Accent : (_hover ? NoiraTheme.BorderHover : NoiraTheme.Border);

            using (GraphicsPath cardPath = NoiraTheme.RoundedRect(rc, 10))
            {
                using (SolidBrush sb = new SolidBrush(bg)) g.FillPath(sb, cardPath);
                using (Pen pen = new Pen(bd, 1f)) g.DrawPath(pen, cardPath);
            }

            // Flat OLED Checkbox (16x16)
            Rectangle chkRect = new Rectangle(14, (this.Height - 16) / 2, 16, 16);
            using (GraphicsPath chkPath = NoiraTheme.RoundedRect(chkRect, 4))
            {
                if (_checked)
                {
                    using (SolidBrush cbg = new SolidBrush(NoiraTheme.Accent)) g.FillPath(cbg, chkPath);
                    NoiraTheme.DrawCheckmark(g, chkRect.X + 3.5f, chkRect.Y + 3.5f, 9f, Color.White, 1.8f);
                }
                else
                {
                    using (SolidBrush ub = new SolidBrush(NoiraTheme.BgChrome)) g.FillPath(ub, chkPath);
                    using (Pen up = new Pen(_hover ? NoiraTheme.AccentHover : NoiraTheme.BorderHover, 1.2f)) g.DrawPath(up, chkPath);
                }
            }

            int badgeW = 128;
            int textX = 42;
            int textW = Math.Max(120, this.Width - textX - badgeW - 26);
            Rectangle titleRect = new Rectangle(textX, 4, textW, 19);
            Rectangle statusRect = new Rectangle(textX, 22, textW, 17);
            using (Font tf = new Font("Segoe UI", 9.0f, FontStyle.Bold))
            using (Font sf = new Font("Segoe UI", 8.0f, FontStyle.Regular))
            {
                TextRenderer.DrawText(g, _comp.Title, tf, titleRect, NoiraTheme.TextPrimary, TextFormatFlags.Left | TextFormatFlags.VerticalCenter | TextFormatFlags.EndEllipsis | TextFormatFlags.NoPrefix);
                TextRenderer.DrawText(g, _comp.StatusText, sf, statusRect, NoiraTheme.TextSecondary, TextFormatFlags.Left | TextFormatFlags.VerticalCenter | TextFormatFlags.EndEllipsis | TextFormatFlags.NoPrefix);
            }

            // Right Status Pill Badge (vector icon + text, zero emojis)
            Rectangle badgeRect = new Rectangle(this.Width - badgeW - 14, (this.Height - 24) / 2, badgeW, 24);
            Color pillBg;
            Color pillBd;
            Color pillFg;
            string pillText;
            bool showCheck = false;
            bool showWarnDot = false;

            if (_checked && !_comp.IsReady)
            {
                pillBg = NoiraTheme.AccentTint;
                pillBd = NoiraTheme.AccentBorder;
                pillFg = NoiraTheme.AccentHover;
                pillText = _comp.ActionText;
            }
            else if (_checked && _comp.IsReady)
            {
                pillBg = NoiraTheme.AccentTint;
                pillBd = NoiraTheme.AccentBorder;
                pillFg = NoiraTheme.AccentHover;
                pillText = "Переустановить";
            }
            else if (_comp.IsReady)
            {
                pillBg = NoiraTheme.SuccessTint;
                pillBd = NoiraTheme.SuccessBorder;
                pillFg = NoiraTheme.Success;
                pillText = "Готово";
                showCheck = true;
            }
            else
            {
                pillBg = NoiraTheme.WarningTint;
                pillBd = NoiraTheme.WarningBorder;
                pillFg = NoiraTheme.Warning;
                pillText = "Пропустить";
                showWarnDot = true;
            }

            using (GraphicsPath bp = NoiraTheme.RoundedRect(badgeRect, 12))
            {
                using (SolidBrush bsb = new SolidBrush(pillBg)) g.FillPath(bsb, bp);
                using (Pen bpen = new Pen(pillBd, 1f)) g.DrawPath(bpen, bp);
            }

            using (Font bf = new Font("Segoe UI", 7.8f, FontStyle.Bold))
            {
                if (showCheck)
                {
                    NoiraTheme.DrawCheckmark(g, badgeRect.X + 28f, badgeRect.Y + 8.5f, 7.5f, pillFg, 1.6f);
                    Rectangle txtRc = new Rectangle(badgeRect.X + 38, badgeRect.Y, badgeRect.Width - 44, badgeRect.Height);
                    TextRenderer.DrawText(g, pillText, bf, txtRc, pillFg, TextFormatFlags.Left | TextFormatFlags.VerticalCenter | TextFormatFlags.EndEllipsis);
                }
                else if (showWarnDot)
                {
                    using (SolidBrush db = new SolidBrush(pillFg)) g.FillEllipse(db, badgeRect.X + 18f, badgeRect.Y + 9f, 6f, 6f);
                    Rectangle txtRc = new Rectangle(badgeRect.X + 28, badgeRect.Y, badgeRect.Width - 34, badgeRect.Height);
                    TextRenderer.DrawText(g, pillText, bf, txtRc, pillFg, TextFormatFlags.Left | TextFormatFlags.VerticalCenter | TextFormatFlags.EndEllipsis);
                }
                else
                {
                    TextRenderer.DrawText(g, pillText, bf, badgeRect, pillFg, TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter | TextFormatFlags.EndEllipsis);
                }
            }
        }
    }

    public class StatusPillLabel : Control
    {
        private Color _dotColor = NoiraTheme.TextSecondary;
        private Color _fg = NoiraTheme.TextSecondary;

        public StatusPillLabel()
        {
            this.SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer | ControlStyles.ResizeRedraw, true);
            this.Font = new Font("Segoe UI", 8.0f, FontStyle.Bold);
        }

        public void SetState(string text, Color dotColor, Color textColor)
        {
            this.Text = text;
            _dotColor = dotColor;
            _fg = textColor;
            Invalidate();
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            Graphics g = e.Graphics;
            g.SmoothingMode = SmoothingMode.AntiAlias;
            g.TextRenderingHint = TextRenderingHint.ClearTypeGridFit;
            Color clearBg = this.Parent != null ? this.Parent.BackColor : NoiraTheme.BgBlack;
            using (SolidBrush clr = new SolidBrush(clearBg)) g.FillRectangle(clr, this.ClientRectangle);

            Size sz = TextRenderer.MeasureText(this.Text ?? "", this.Font);
            int totalW = Math.Min(this.Width, sz.Width + 14);
            int startX = Math.Max(0, this.Width - totalW);
            using (SolidBrush db = new SolidBrush(_dotColor))
            {
                g.FillEllipse(db, startX, (this.Height - 6) / 2f, 6f, 6f);
            }
            Rectangle tr = new Rectangle(startX + 10, 0, Math.Max(10, this.Width - startX - 10), this.Height);
            TextRenderer.DrawText(g, this.Text ?? "", this.Font, tr, _fg, TextFormatFlags.Left | TextFormatFlags.VerticalCenter | TextFormatFlags.EndEllipsis | TextFormatFlags.NoPrefix);
        }
    }

    public class SetupForm : Form
    {
        private string _customTarget;
        private bool _startInUninstall;
        private bool _isUninstallMode;
        private SystemAuditReport _report;

        // Shared Chrome
        private Label _titleLabel;
        private NoiraButton _modeSwitchBtn;
        private Panel _installPanel;
        private Panel _uninstallPanel;

        // Install Mode Controls
        private TextBox _pathBox;
        private NoiraButton _browseBtn;
        private NoiraButton _rescanBtn;
        private Panel _cardsPanel;
        private List<NoiraComponentCard> _cards = new List<NoiraComponentCard>();
        private StatusPillLabel _osPillLbl;
        private StatusPillLabel _gpuPillLbl;
        private NoiraProgressBar _progressBar;
        private Label _phaseLabel;
        private NoiraLogBox _logBox;
        private NoiraCheckBox _autostartChk;
        private NoiraButton _launchBtn;
        private NoiraButton _installBtn;
        private NoiraButton _closeBtn;

        // Uninstall Mode Controls
        private Label _uninstTargetLbl;
        private NoiraCheckBox _keepDataChk;
        private NoiraProgressBar _uninstProgressBar;
        private Label _uninstPhaseLabel;
        private NoiraLogBox _uninstLogBox;
        private NoiraButton _uninstConfirmBtn;
        private NoiraButton _uninstCancelBtn;

        private bool _busy;
        private Point _dragStart;
        private bool _dragging;

        public SetupForm(string customTarget, bool startInUninstall = false)
        {
            _customTarget = customTarget;
            _startInUninstall = startInUninstall;
            InitializeUi();
            string srcRoot = InstallerEngine.ResolveSourceRoot();
            string defTarget = InstallerEngine.ResolveDefaultTargetDir(srcRoot, _customTarget);
            _pathBox.Text = defTarget;
            _autostartChk.Checked = InstallerEngine.IsAutostartEnabledFor(defTarget);

            if (_startInUninstall)
            {
                SwitchMode(true);
            }
            else
            {
                SwitchMode(false);
                this.Shown += delegate { RunAuditToUi(); };
            }
        }

        public void ShowUninstallScreenForPreview()
        {
            SwitchMode(true);
        }

        protected override CreateParams CreateParams
        {
            get
            {
                CreateParams cp = base.CreateParams;
                cp.ClassStyle |= 0x00020000; // CS_DROPSHADOW
                return cp;
            }
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            base.OnPaint(e);
            using (Pen borderPen = new Pen(NoiraTheme.Border, 1f))
            {
                e.Graphics.DrawRectangle(borderPen, 0, 0, this.Width - 1, this.Height - 1);
            }
        }

        private void AttachDrag(Control ctrl)
        {
            ctrl.MouseDown += delegate(object s, MouseEventArgs e)
            {
                if (e.Button == MouseButtons.Left) { _dragging = true; _dragStart = new Point(e.X, e.Y); }
            };
            ctrl.MouseMove += delegate(object s, MouseEventArgs e)
            {
                if (_dragging)
                {
                    Point screen = ctrl.PointToScreen(new Point(e.X, e.Y));
                    this.Location = new Point(screen.X - _dragStart.X, screen.Y - _dragStart.Y);
                }
            };
            ctrl.MouseUp += delegate { _dragging = false; };
        }

        private void InitializeUi()
        {
            this.FormBorderStyle = FormBorderStyle.None;
            this.Text = InstallerEngine.AppDisplayName + " — Мастер установки";
            this.Size = new Size(920, 780);
            this.StartPosition = FormStartPosition.CenterScreen;
            this.BackColor = NoiraTheme.BgBlack;
            this.ForeColor = NoiraTheme.TextPrimary;
            this.Font = new Font("Segoe UI", 9.2f);
            this.DoubleBuffered = true;

            string ico = Path.Combine(InstallerEngine.ResolveSourceRoot(), "Assistant", "nl_assistant.ico");
            if (File.Exists(ico))
            {
                try { this.Icon = new Icon(ico); } catch { }
            }

            // 1. Frameless OLED TitleBar (#050507)
            Panel titleBar = new Panel { Location = new Point(1, 1), Size = new Size(this.Width - 2, 36), BackColor = NoiraTheme.BgChrome };
            titleBar.Paint += delegate(object s, PaintEventArgs e)
            {
                using (Pen p = new Pen(NoiraTheme.Border, 1f)) e.Graphics.DrawLine(p, 0, titleBar.Height - 1, titleBar.Width, titleBar.Height - 1);
            };

            Panel miniLogo = new Panel { Location = new Point(14, 7), Size = new Size(22, 22), BackColor = NoiraTheme.BgChrome };
            miniLogo.Paint += delegate(object s, PaintEventArgs e) { NoiraTheme.DrawNoiraLogo(e.Graphics, new Rectangle(0, 0, 22, 22)); };

            _titleLabel = new Label
            {
                Text = "NoiraLimai PC Control v5.0  ·  Мастер установки",
                Location = new Point(42, 9),
                AutoSize = true,
                ForeColor = NoiraTheme.TextSecondary,
                Font = new Font("Segoe UI", 8.6f, FontStyle.Bold),
                BackColor = NoiraTheme.BgChrome
            };

            _modeSwitchBtn = new NoiraButton("Удалить", NoiraBtnStyle.DangerGhost, 6)
            {
                Location = new Point(titleBar.Width - 188, 6),
                Size = new Size(88, 24),
                Visible = false
            };
            _modeSwitchBtn.Click += delegate
            {
                if (_busy) return;
                SwitchMode(!_isUninstallMode);
            };

            NoiraButton minBtn = new NoiraButton("", NoiraBtnStyle.TitleMin, 0) { Location = new Point(titleBar.Width - 92, 0), Size = new Size(46, 35) };
            NoiraButton topCloseBtn = new NoiraButton("", NoiraBtnStyle.TitleClose, 0) { Location = new Point(titleBar.Width - 46, 0), Size = new Size(46, 35) };
            minBtn.Click += delegate { this.WindowState = FormWindowState.Minimized; };
            topCloseBtn.Click += delegate { this.Close(); };

            AttachDrag(titleBar);
            AttachDrag(_titleLabel);
            AttachDrag(miniLogo);
            titleBar.Controls.Add(miniLogo);
            titleBar.Controls.Add(_titleLabel);
            titleBar.Controls.Add(_modeSwitchBtn);
            titleBar.Controls.Add(minBtn);
            titleBar.Controls.Add(topCloseBtn);
            this.Controls.Add(titleBar);

            // 2. Install View Panel
            _installPanel = new Panel { Location = new Point(1, 37), Size = new Size(this.Width - 2, this.Height - 38), BackColor = NoiraTheme.BgBlack };
            BuildInstallView(_installPanel);
            this.Controls.Add(_installPanel);

            // 3. Uninstall View Panel
            _uninstallPanel = new Panel { Location = new Point(1, 37), Size = new Size(this.Width - 2, this.Height - 38), BackColor = NoiraTheme.BgBlack, Visible = false };
            BuildUninstallView(_uninstallPanel);
            this.Controls.Add(_uninstallPanel);
        }

        private void BuildInstallView(Panel host)
        {
            int pad = 24;
            int contentW = host.Width - pad * 2;

            // Brand Header
            Panel brandPanel = new Panel { Location = new Point(pad, 14), Size = new Size(contentW, 52), BackColor = NoiraTheme.BgBlack };
            Panel logoBox = new Panel { Location = new Point(0, 4), Size = new Size(44, 44), BackColor = NoiraTheme.BgBlack };
            logoBox.Paint += delegate(object s, PaintEventArgs e) { NoiraTheme.DrawNoiraLogo(e.Graphics, new Rectangle(0, 0, 44, 44)); };

            Label brandName = new Label
            {
                Text = "NoiraLimai",
                Location = new Point(56, 3),
                AutoSize = true,
                ForeColor = NoiraTheme.TextPrimary,
                Font = new Font("Segoe UI", 14.5f, FontStyle.Bold),
                BackColor = NoiraTheme.BgBlack
            };
            Label brandVer = new Label
            {
                Text = "v5.0",
                Location = new Point(172, 9),
                Size = new Size(40, 20),
                TextAlign = ContentAlignment.MiddleCenter,
                ForeColor = NoiraTheme.AccentHover,
                BackColor = NoiraTheme.AccentTint,
                Font = new Font("Segoe UI", 7.8f, FontStyle.Bold)
            };
            brandVer.Paint += delegate(object s, PaintEventArgs e)
            {
                using (Pen p = new Pen(NoiraTheme.AccentBorder, 1f)) e.Graphics.DrawRectangle(p, 0, 0, brandVer.Width - 1, brandVer.Height - 1);
            };
            Label brandSub = new Label
            {
                Text = "Диагностика системы и доустановка недостающих компонентов",
                Location = new Point(57, 30),
                AutoSize = true,
                ForeColor = NoiraTheme.TextSecondary,
                Font = new Font("Segoe UI", 8.5f),
                BackColor = NoiraTheme.BgBlack
            };

            _osPillLbl = new StatusPillLabel { Location = new Point(contentW - 330, 5), Size = new Size(330, 20) };
            _osPillLbl.SetState("ОС: Сканирование...", NoiraTheme.TextMuted, NoiraTheme.TextSecondary);
            _gpuPillLbl = new StatusPillLabel { Location = new Point(contentW - 330, 27), Size = new Size(330, 20) };
            _gpuPillLbl.SetState("GPU / TTS: Определение...", NoiraTheme.TextMuted, NoiraTheme.TextSecondary);

            AttachDrag(brandPanel);
            brandPanel.Controls.Add(logoBox);
            brandPanel.Controls.Add(brandName);
            brandPanel.Controls.Add(brandVer);
            brandPanel.Controls.Add(brandSub);
            brandPanel.Controls.Add(_osPillLbl);
            brandPanel.Controls.Add(_gpuPillLbl);
            host.Controls.Add(brandPanel);

            // Path Card (#0B0B0E)
            Panel pathCard = new Panel { Location = new Point(pad, 76), Size = new Size(contentW, 60), BackColor = NoiraTheme.BgBlack };
            pathCard.Paint += delegate(object s, PaintEventArgs e)
            {
                e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
                Rectangle rc = new Rectangle(0, 0, pathCard.Width - 1, pathCard.Height - 1);
                using (GraphicsPath gp = NoiraTheme.RoundedRect(rc, 12))
                {
                    using (SolidBrush sb = new SolidBrush(NoiraTheme.BgCard)) e.Graphics.FillPath(sb, gp);
                    using (Pen pen = new Pen(NoiraTheme.Border, 1f)) e.Graphics.DrawPath(pen, gp);
                }
            };
            Label pathLbl = new Label
            {
                Text = "ПАПКА УСТАНОВКИ",
                Location = new Point(16, 8),
                AutoSize = true,
                ForeColor = NoiraTheme.TextMuted,
                Font = new Font("Segoe UI", 7.3f, FontStyle.Bold),
                BackColor = NoiraTheme.BgCard
            };
            int inputW = contentW - 246;
            Panel inputWrap = new Panel { Location = new Point(16, 26), Size = new Size(inputW, 26), BackColor = NoiraTheme.BgCard };
            inputWrap.Paint += delegate(object s, PaintEventArgs e)
            {
                e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
                Rectangle rc = new Rectangle(0, 0, inputWrap.Width - 1, inputWrap.Height - 1);
                using (GraphicsPath gp = NoiraTheme.RoundedRect(rc, 7))
                {
                    using (SolidBrush sb = new SolidBrush(NoiraTheme.BgChrome)) e.Graphics.FillPath(sb, gp);
                    using (Pen pen = new Pen(NoiraTheme.Border, 1f)) e.Graphics.DrawPath(pen, gp);
                }
            };
            _pathBox = new TextBox
            {
                Location = new Point(10, 5),
                Width = inputW - 20,
                BackColor = NoiraTheme.BgChrome,
                ForeColor = NoiraTheme.TextPrimary,
                BorderStyle = BorderStyle.None,
                Font = new Font("Consolas", 8.8f)
            };
            inputWrap.Controls.Add(_pathBox);

            _browseBtn = new NoiraButton("Обзор...", NoiraBtnStyle.Secondary, 7) { Location = new Point(inputW + 26, 25), Size = new Size(96, 28) };
            _rescanBtn = new NoiraButton("Проверить", NoiraBtnStyle.Secondary, 7) { Location = new Point(inputW + 130, 25), Size = new Size(100, 28) };
            _browseBtn.Click += OnBrowse;
            _rescanBtn.Click += delegate { RunAuditToUi(); };

            pathCard.Controls.Add(pathLbl);
            pathCard.Controls.Add(inputWrap);
            pathCard.Controls.Add(_browseBtn);
            pathCard.Controls.Add(_rescanBtn);
            host.Controls.Add(pathCard);

            // 8 Component Cards Panel — exact fit (8 * 44 + 7 * 5 = 387px <= 390px), ZERO scrollbar overflow!
            _cardsPanel = new Panel
            {
                Location = new Point(pad, 148),
                Size = new Size(contentW, 390),
                BackColor = NoiraTheme.BgBlack,
                AutoScroll = false
            };
            host.Controls.Add(_cardsPanel);

            // Progress Section
            _phaseLabel = new Label
            {
                Location = new Point(pad + 2, 548),
                Size = new Size(contentW - 4, 18),
                ForeColor = NoiraTheme.TextSecondary,
                Font = new Font("Segoe UI", 8.5f),
                Text = "Подготовка диагностики...",
                BackColor = NoiraTheme.BgBlack
            };
            _progressBar = new NoiraProgressBar { Location = new Point(pad, 570), Size = new Size(contentW, 6) };
            host.Controls.Add(_phaseLabel);
            host.Controls.Add(_progressBar);

            // Custom OLED Log Terminal (no white WinForms scrollbars!)
            _logBox = new NoiraLogBox { Location = new Point(pad, 586), Size = new Size(contentW, 88) };
            host.Controls.Add(_logBox);

            // Footer Bar (#050507)
            Panel footer = new Panel { Location = new Point(0, host.Height - 58), Size = new Size(host.Width, 58), BackColor = NoiraTheme.BgChrome };
            footer.Paint += delegate(object s, PaintEventArgs e)
            {
                using (Pen p = new Pen(NoiraTheme.Border, 1f)) e.Graphics.DrawLine(p, 0, 0, footer.Width, 0);
            };

            _autostartChk = new NoiraCheckBox("Запускать вместе с Windows", false)
            {
                Location = new Point(pad, 17),
                Size = new Size(250, 24)
            };

            _launchBtn = new NoiraButton("Запустить", NoiraBtnStyle.Success, 8) { Location = new Point(host.Width - 462, 11), Size = new Size(124, 36), Visible = false };
            _installBtn = new NoiraButton("Установить", NoiraBtnStyle.Primary, 8) { Location = new Point(host.Width - 330, 11), Size = new Size(198, 36) };
            _closeBtn = new NoiraButton("Закрыть", NoiraBtnStyle.Secondary, 8) { Location = new Point(host.Width - 124, 11), Size = new Size(100, 36) };

            _installBtn.Click += OnInstallClick;
            _launchBtn.Click += OnLaunchClick;
            _closeBtn.Click += delegate { this.Close(); };

            footer.Controls.Add(_autostartChk);
            footer.Controls.Add(_launchBtn);
            footer.Controls.Add(_installBtn);
            footer.Controls.Add(_closeBtn);
            host.Controls.Add(footer);
        }

        private void BuildUninstallView(Panel host)
        {
            int pad = 24;
            int contentW = host.Width - pad * 2;

            // Header with vector trash badge
            Panel header = new Panel { Location = new Point(pad, 24), Size = new Size(contentW, 56), BackColor = NoiraTheme.BgBlack };
            Panel iconWrap = new Panel { Location = new Point(0, 4), Size = new Size(46, 46), BackColor = NoiraTheme.BgBlack };
            iconWrap.Paint += delegate(object s, PaintEventArgs e)
            {
                e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
                Rectangle rc = new Rectangle(0, 0, 45, 45);
                using (GraphicsPath gp = NoiraTheme.RoundedRect(rc, 12))
                {
                    using (SolidBrush sb = new SolidBrush(NoiraTheme.DangerTint)) e.Graphics.FillPath(sb, gp);
                    using (Pen pen = new Pen(NoiraTheme.DangerBorder, 1f)) e.Graphics.DrawPath(pen, gp);
                }
                NoiraTheme.DrawTrashIcon(e.Graphics, new RectangleF(13f, 13f, 20f, 20f), NoiraTheme.DangerHover, 1.6f);
            };
            Label hTitle = new Label
            {
                Text = "Удаление NoiraLimai v5.0",
                Location = new Point(60, 4),
                AutoSize = true,
                ForeColor = NoiraTheme.TextPrimary,
                Font = new Font("Segoe UI", 14.5f, FontStyle.Bold),
                BackColor = NoiraTheme.BgBlack
            };
            _uninstTargetLbl = new Label
            {
                Text = "Папка: ...",
                Location = new Point(61, 32),
                Size = new Size(contentW - 64, 20),
                ForeColor = NoiraTheme.TextSecondary,
                Font = new Font("Consolas", 8.4f),
                BackColor = NoiraTheme.BgBlack
            };
            header.Controls.Add(iconWrap);
            header.Controls.Add(hTitle);
            header.Controls.Add(_uninstTargetLbl);
            host.Controls.Add(header);

            // What will be removed card
            Panel infoCard = new Panel { Location = new Point(pad, 98), Size = new Size(contentW, 210), BackColor = NoiraTheme.BgBlack };
            infoCard.Paint += delegate(object s, PaintEventArgs e)
            {
                e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
                g_DrawCard(e.Graphics, new Rectangle(0, 0, infoCard.Width - 1, infoCard.Height - 1), NoiraTheme.BgCard, NoiraTheme.Border, 12);
                string[] items = new string[]
                {
                    "Остановка процессов NoiraLimai.exe и python-воркеров строго из указанной папки",
                    "Удаление программных модулей (Assistant, shared, plugins, discordbot, tgbotforpc)",
                    "Удаление виртуальных окружений (.venv, .venv_tts) и временных кэшей",
                    "Удаление ярлыков (Рабочий стол: NoiraLimai v5.0.lnk / NoiraLimai.lnk, меню «Пуск»)",
                    "Удаление автозагрузки (Run\\NoiraLimai) и записи в «Установка и удаление программ»"
                };
                using (Font hdrF = new Font("Segoe UI", 8.0f, FontStyle.Bold))
                using (Font rowF = new Font("Segoe UI", 9.0f, FontStyle.Regular))
                {
                    TextRenderer.DrawText(e.Graphics, "ЧТО БУДЕТ ВЫПОЛНЕНО", hdrF, new Rectangle(20, 16, infoCard.Width - 40, 18), NoiraTheme.TextMuted, TextFormatFlags.Left | TextFormatFlags.VerticalCenter);
                    int ry = 46;
                    foreach (string it in items)
                    {
                        using (SolidBrush db = new SolidBrush(NoiraTheme.DangerHover))
                        {
                            e.Graphics.FillEllipse(db, 22f, ry + 7f, 6f, 6f);
                        }
                        TextRenderer.DrawText(e.Graphics, it, rowF, new Rectangle(38, ry, infoCard.Width - 58, 22), NoiraTheme.TextPrimary, TextFormatFlags.Left | TextFormatFlags.VerticalCenter | TextFormatFlags.EndEllipsis);
                        ry += 30;
                    }
                }
            };
            host.Controls.Add(infoCard);

            // Keep Data Card (CHECKED BY DEFAULT!)
            Panel keepCard = new Panel { Location = new Point(pad, 324), Size = new Size(contentW, 74), BackColor = NoiraTheme.BgBlack };
            keepCard.Paint += delegate(object s, PaintEventArgs e)
            {
                e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
                g_DrawCard(e.Graphics, new Rectangle(0, 0, keepCard.Width - 1, keepCard.Height - 1), NoiraTheme.BgCard, NoiraTheme.Border, 12);
            };
            _keepDataChk = new NoiraCheckBox(
                "Сохранить мои данные, настройки и скачанную музыку",
                true,
                "Оставит нетронутыми data/, .env, scenarios.json, *.session, локальные плейлисты и модели"
            )
            {
                Location = new Point(20, 15),
                Size = new Size(contentW - 40, 44),
                BackColor = NoiraTheme.BgCard
            };
            _keepDataChk.CheckedChanged += delegate
            {
                _keepDataChk.DangerAccent = !_keepDataChk.Checked;
                _uninstConfirmBtn.Text = _keepDataChk.Checked ? "Удалить программу" : "Удалить полностью";
            };
            keepCard.Controls.Add(_keepDataChk);
            host.Controls.Add(keepCard);

            // Progress + Log
            _uninstPhaseLabel = new Label
            {
                Location = new Point(pad + 2, 420),
                Size = new Size(contentW - 4, 18),
                ForeColor = NoiraTheme.TextSecondary,
                Font = new Font("Segoe UI", 8.5f),
                Text = "Готово к безопасному удалению. Подтвердите действие ниже.",
                BackColor = NoiraTheme.BgBlack
            };
            _uninstProgressBar = new NoiraProgressBar
            {
                Location = new Point(pad, 444),
                Size = new Size(contentW, 6),
                FillColor = NoiraTheme.Danger
            };
            _uninstLogBox = new NoiraLogBox { Location = new Point(pad, 464), Size = new Size(contentW, 198) };
            _uninstLogBox.AppendLine("Режим деинсталляции подготовлен. Личные данные будут сохранены по умолчанию.");
            host.Controls.Add(_uninstPhaseLabel);
            host.Controls.Add(_uninstProgressBar);
            host.Controls.Add(_uninstLogBox);

            // Footer Bar (#050507)
            Panel footer = new Panel { Location = new Point(0, host.Height - 58), Size = new Size(host.Width, 58), BackColor = NoiraTheme.BgChrome };
            footer.Paint += delegate(object s, PaintEventArgs e)
            {
                using (Pen p = new Pen(NoiraTheme.Border, 1f)) e.Graphics.DrawLine(p, 0, 0, footer.Width, 0);
            };

            Label note = new Label
            {
                Text = "Сторонние Python-процессы и системный Python не затрагиваются",
                Location = new Point(pad, 20),
                AutoSize = true,
                ForeColor = NoiraTheme.TextMuted,
                Font = new Font("Segoe UI", 8.2f),
                BackColor = NoiraTheme.BgChrome
            };

            _uninstConfirmBtn = new NoiraButton("Удалить программу", NoiraBtnStyle.Danger, 8) { Location = new Point(host.Width - 320, 11), Size = new Size(188, 36) };
            _uninstCancelBtn = new NoiraButton("Отмена", NoiraBtnStyle.Secondary, 8) { Location = new Point(host.Width - 124, 11), Size = new Size(100, 36) };

            _uninstConfirmBtn.Click += OnUninstallConfirmClick;
            _uninstCancelBtn.Click += delegate
            {
                if (_busy) return;
                if (_startInUninstall) this.Close();
                else SwitchMode(false);
            };

            footer.Controls.Add(note);
            footer.Controls.Add(_uninstConfirmBtn);
            footer.Controls.Add(_uninstCancelBtn);
            host.Controls.Add(footer);
        }

        private static void g_DrawCard(Graphics g, Rectangle rc, Color bg, Color bd, int radius)
        {
            using (GraphicsPath gp = NoiraTheme.RoundedRect(rc, radius))
            {
                using (SolidBrush sb = new SolidBrush(bg)) g.FillPath(sb, gp);
                using (Pen pen = new Pen(bd, 1f)) g.DrawPath(pen, gp);
            }
        }

        private void SwitchMode(bool uninstall)
        {
            _isUninstallMode = uninstall;
            _installPanel.Visible = !uninstall;
            _uninstallPanel.Visible = uninstall;
            if (uninstall)
            {
                _titleLabel.Text = "NoiraLimai PC Control v5.0  ·  Удаление";
                _modeSwitchBtn.Text = "Назад";
                _modeSwitchBtn.Visible = !_startInUninstall;
                _uninstTargetLbl.Text = "Папка: " + (_pathBox.Text ?? "").Trim();
            }
            else
            {
                _titleLabel.Text = "NoiraLimai PC Control v5.0  ·  Мастер установки";
                _modeSwitchBtn.Text = "Удалить";
                _modeSwitchBtn.Visible = (_report != null && _report.IsInstalledAtTarget) || InstallerEngine.IsInstalledInDirectory(_pathBox.Text);
            }
        }

        private void OnBrowse(object sender, EventArgs e)
        {
            using (FolderBrowserDialog fbd = new FolderBrowserDialog())
            {
                fbd.SelectedPath = _pathBox.Text;
                if (fbd.ShowDialog() == DialogResult.OK)
                {
                    _customTarget = fbd.SelectedPath;
                    _pathBox.Text = _customTarget;
                    _autostartChk.Checked = InstallerEngine.IsAutostartEnabledFor(_customTarget);
                    RunAuditToUi();
                }
            }
        }

        private void RunAuditToUi()
        {
            if (_busy) return;
            string srcRoot = InstallerEngine.ResolveSourceRoot();
            string target = string.IsNullOrEmpty(_pathBox.Text)
                ? InstallerEngine.ResolveDefaultTargetDir(srcRoot, _customTarget)
                : _pathBox.Text.Trim();
            _pathBox.Text = target;
            _rescanBtn.Enabled = false;
            _installBtn.Enabled = false;
            _phaseLabel.Text = "Сканирование установленных компонентов...";

            Thread auditThread = new Thread(delegate()
            {
                SystemAuditReport rep = InstallerEngine.AuditSystem(srcRoot, target);
                if (this.IsDisposed) return;
                try
                {
                    this.BeginInvoke(new Action(delegate()
                    {
                        if (this.IsDisposed) return;
                        ApplyAuditReportToUi(rep, target);
                        _rescanBtn.Enabled = true;
                        _installBtn.Enabled = true;
                    }));
                }
                catch { }
            });
            auditThread.IsBackground = true;
            auditThread.Start();
        }

        private void RefreshInstallButtonState()
        {
            int selectedCount = 0;
            foreach (NoiraComponentCard card in _cards)
            {
                if (card.Checked) selectedCount++;
            }
            _installBtn.Text = selectedCount > 0 ? ("Установить (" + selectedCount + ")") : "Перепроверить";
        }

        private void ApplyAuditReportToUi(SystemAuditReport rep, string target)
        {
            _report = rep;
            _osPillLbl.SetState(rep.OsName, rep.IsWindows10 ? NoiraTheme.Success : NoiraTheme.Warning, rep.IsWindows10 ? NoiraTheme.Success : NoiraTheme.Warning);
            _gpuPillLbl.SetState(
                rep.HasNvidiaGpu ? ("GPU: " + rep.GpuName + " (CUDA)") : "GPU NVIDIA не найден (CPU / Edge-TTS)",
                rep.HasNvidiaGpu ? NoiraTheme.AccentHover : NoiraTheme.TextMuted,
                rep.HasNvidiaGpu ? NoiraTheme.TextPrimary : NoiraTheme.TextSecondary
            );

            _modeSwitchBtn.Visible = !_isUninstallMode && rep.IsInstalledAtTarget;
            _autostartChk.Checked = InstallerEngine.IsAutostartEnabledFor(target);

            _cardsPanel.SuspendLayout();
            _cardsPanel.Controls.Clear();
            _cards.Clear();
            int y = 0;
            int needCount = 0;
            foreach (ComponentCheckResult c in _report.Components)
            {
                NoiraComponentCard card = new NoiraComponentCard(c);
                card.Location = new Point(0, y);
                card.Width = _cardsPanel.Width;
                card.CheckedChanged += delegate { RefreshInstallButtonState(); };
                _cardsPanel.Controls.Add(card);
                _cards.Add(card);
                y += 49;
                if (c.DefaultChecked) needCount++;
            }
            _cardsPanel.ResumeLayout();

            RefreshInstallButtonState();
            _phaseLabel.Text = needCount > 0 ? "Готово к установке. Отмечены только недостающие компоненты." : "Все компоненты готовы к работе.";
            bool appReady = File.Exists(Path.Combine(target, "Assistant", "NoiraLimai.exe")) && File.Exists(Path.Combine(target, ".venv", "Scripts", "python.exe"));
            _launchBtn.Visible = appReady && needCount == 0;
            AppendLog("Диагностика завершена. Не хватает компонентов: " + needCount + " из " + _report.Components.Count);
        }

        private void AppendLog(string msg)
        {
            if (this.InvokeRequired)
            {
                try { this.BeginInvoke(new Action<string>(AppendLog), msg); } catch { }
                return;
            }
            _logBox.AppendLine(DateTime.Now.ToString("[HH:mm:ss] ") + msg);
        }

        private void AppendUninstallLog(string msg)
        {
            if (this.InvokeRequired)
            {
                try { this.BeginInvoke(new Action<string>(AppendUninstallLog), msg); } catch { }
                return;
            }
            _uninstLogBox.AppendLine(DateTime.Now.ToString("[HH:mm:ss] ") + msg);
        }

        private void UpdateProgress(int pct, string phase)
        {
            if (this.InvokeRequired)
            {
                try { this.BeginInvoke(new Action<int, string>(UpdateProgress), pct, phase); } catch { }
                return;
            }
            _progressBar.Value = pct;
            _phaseLabel.Text = phase;
        }

        private void UpdateUninstallProgress(int pct, string phase)
        {
            if (this.InvokeRequired)
            {
                try { this.BeginInvoke(new Action<int, string>(UpdateUninstallProgress), pct, phase); } catch { }
                return;
            }
            _uninstProgressBar.Value = pct;
            _uninstPhaseLabel.Text = phase;
        }

        private void OnInstallClick(object sender, EventArgs e)
        {
            if (_busy || _report == null) return;
            List<string> selected = new List<string>();
            foreach (NoiraComponentCard card in _cards)
            {
                if (card.Checked) selected.Add(card.Key);
            }
            if (selected.Count == 0)
            {
                RunAuditToUi();
                return;
            }

            _report.TargetDir = _pathBox.Text.Trim();
            bool enableAutostart = _autostartChk.Checked;
            _busy = true;
            _installBtn.Enabled = false;
            _rescanBtn.Enabled = false;
            _browseBtn.Enabled = false;
            _modeSwitchBtn.Enabled = false;
            foreach (NoiraComponentCard card in _cards) card.Enabled = false;

            Thread t = new Thread(delegate()
            {
                bool ok = InstallerEngine.RunInstallation(_report, selected, enableAutostart, AppendLog, UpdateProgress);
                try
                {
                    this.BeginInvoke(new Action(delegate()
                    {
                        _busy = false;
                        _installBtn.Enabled = true;
                        _rescanBtn.Enabled = true;
                        _browseBtn.Enabled = true;
                        _modeSwitchBtn.Enabled = true;
                        RunAuditToUi();
                        if (ok)
                        {
                            MessageBox.Show("Установка NoiraLimai v5.0 успешно завершена!", "NoiraLimai Setup", MessageBoxButtons.OK, MessageBoxIcon.Information);
                        }
                        else
                        {
                            MessageBox.Show("Во время установки возникла ошибка. Подробности смотрите в журнале.", "NoiraLimai Setup", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                        }
                    }));
                }
                catch { }
            });
            t.IsBackground = true;
            t.Start();
        }

        private void OnUninstallConfirmClick(object sender, EventArgs e)
        {
            if (_busy) return;
            string target = (_pathBox.Text ?? "").Trim();
            bool keepData = _keepDataChk.Checked;

            string confirmMsg = keepData
                ? "Удалить файлы программы NoiraLimai из:\n" + target + "\n\nЛичные данные (data/, .env, scenarios.json, *.session) будут сохранены."
                : "ВНИМАНИЕ: Папка будет удалена ПОЛНОСТЬЮ вместе со всеми данными и настройками:\n" + target + "\n\nПродолжить?";
            if (MessageBox.Show(confirmMsg, "Удаление NoiraLimai v5.0", MessageBoxButtons.YesNo, keepData ? MessageBoxIcon.Question : MessageBoxIcon.Warning) != DialogResult.Yes)
            {
                return;
            }

            _busy = true;
            _uninstConfirmBtn.Enabled = false;
            _uninstCancelBtn.Enabled = false;
            _keepDataChk.Enabled = false;
            _modeSwitchBtn.Enabled = false;

            Thread t = new Thread(delegate()
            {
                bool deferredDelete;
                bool ok = InstallerEngine.RunUninstall(target, keepData, AppendUninstallLog, UpdateUninstallProgress, out deferredDelete);
                try
                {
                    this.BeginInvoke(new Action(delegate()
                    {
                        _busy = false;
                        _uninstCancelBtn.Enabled = true;
                        _uninstCancelBtn.Text = "Закрыть";
                        _modeSwitchBtn.Enabled = true;
                        if (ok)
                        {
                            MessageBox.Show(
                                keepData ? "NoiraLimai v5.0 удалена. Личные данные и настройки сохранены." : "NoiraLimai v5.0 полностью удалена.",
                                "NoiraLimai Setup",
                                MessageBoxButtons.OK,
                                MessageBoxIcon.Information
                            );
                            if (deferredDelete && !keepData)
                            {
                                InstallerEngine.ScheduleDeferredSelfDelete(target);
                            }
                            this.Close();
                        }
                        else
                        {
                            _uninstConfirmBtn.Enabled = true;
                            _keepDataChk.Enabled = true;
                            MessageBox.Show("Не удалось завершить удаление. Подробности смотрите в журнале.", "NoiraLimai Setup", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                        }
                    }));
                }
                catch { }
            });
            t.IsBackground = true;
            t.Start();
        }

        private void OnLaunchClick(object sender, EventArgs e)
        {
            string exe = Path.Combine(_pathBox.Text.Trim(), "Assistant", "NoiraLimai.exe");
            if (File.Exists(exe))
            {
                Process.Start(new ProcessStartInfo(exe) { UseShellExecute = true, WorkingDirectory = Path.GetDirectoryName(exe) });
                this.Close();
            }
        }
    }
}
