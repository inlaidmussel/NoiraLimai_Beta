using System;
using System.Collections.Generic;
using System.ComponentModel;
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

[assembly: System.Reflection.AssemblyTitle("NoiraLimai v3.0 — Мастер установки")]
[assembly: System.Reflection.AssemblyDescription("Умный установщик NoiraLimai: диагностика окружения, C++, Python, зависимости, FFmpeg, голоса Ноиры и локальная LLM Limai")]
[assembly: System.Reflection.AssemblyCompany("NoiraLimai")]
[assembly: System.Reflection.AssemblyProduct("NoiraLimai Setup")]
[assembly: System.Reflection.AssemblyCopyright("Copyright © 2026 NoiraLimai")]
[assembly: System.Reflection.AssemblyFileVersion("3.0.0.0")]
[assembly: System.Reflection.AssemblyVersion("3.0.0.0")]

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
            bool silentInstall = false;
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
                    else if (low == "--silent" || low == "/silent") silentInstall = true;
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
                if (jsonOut)
                {
                    Console.OutputEncoding = Encoding.UTF8;
                    Console.WriteLine(InstallerEngine.SerializeReportJson(report));
                }
                else
                {
                    Console.OutputEncoding = Encoding.UTF8;
                    InstallerEngine.PrintReportText(report);
                }
                return 0;
            }

            if (silentInstall)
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
                bool ok = InstallerEngine.RunInstallation(report, selected, delegate(string line)
                {
                    Console.WriteLine(line);
                }, delegate(int pct, string phase) { });
                return ok ? 0 : 1;
            }

            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new SetupForm(customTarget));
            return 0;
        }
    }

    static class InstallerEngine
    {
        public static readonly string[] CorePackages = new string[]
        {
            "PySide6:PySide6",
            "google.genai:google-genai",
            "requests:requests",
            "aiohttp:aiohttp",
            "psutil:psutil",
            "discord:discord.py",
            "nacl:PyNaCl",
            "davey:davey",
            "yt_dlp:yt-dlp",
            "edge_tts:edge-tts",
            "gradio_client:gradio_client",
            "telethon:Telethon",
            "python_socks:python-socks",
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
            "sounddevice:sounddevice",
            "numpy:numpy",
            "torch:torch",
            "silero_vad:silero-vad",
            "speech_recognition:SpeechRecognition",
            "onnxruntime:onnxruntime",
            "openwakeword:openwakeword"
        };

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

        public static SystemAuditReport AuditSystem(string sourceRoot, string targetDir)
        {
            SystemAuditReport rep = new SystemAuditReport();
            rep.SourceRoot = sourceRoot;
            rep.TargetDir = targetDir;

            // 1. OS Check
            CheckOs(rep);
            // 2. C++ Redistributable x64
            ComponentCheckResult vcpp = CheckVcRedist();
            rep.Components.Add(vcpp);
            // 3. Python (prefer 3.14 / 3.11-3.14)
            ComponentCheckResult pyCheck = CheckPython(rep);
            rep.Components.Add(pyCheck);
            // 4. .venv & Core Python dependencies
            ComponentCheckResult coreCheck = CheckCoreDependencies(rep);
            rep.Components.Add(coreCheck);
            // 5. GPU & Local TTS Runtime (Coqui XTTS-v2)
            ComponentCheckResult ttsCheck = CheckTtsRuntime(rep);
            rep.Components.Add(ttsCheck);
            // 6. Голоса Ноиры (xtts_v2 + silero_v4)
            ComponentCheckResult voiceCheck = CheckVoices(rep);
            rep.Components.Add(voiceCheck);
            // 7. FFmpeg
            ComponentCheckResult ffCheck = CheckFfmpeg(rep);
            rep.Components.Add(ffCheck);
            // 8. Локальная LLM Limai (опционально)
            ComponentCheckResult limaiCheck = CheckLimaiLlm(rep);
            rep.Components.Add(limaiCheck);
            // 9. DAVE patch + .env + launcher + shortcut
            ComponentCheckResult postCheck = CheckPostSetup(rep);
            rep.Components.Add(postCheck);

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

            // Реестр (3.14 -> 3.13 -> 3.12 -> 3.11 -> 3.15)
            foreach (string ver in new string[] { "3.14", "3.13", "3.12", "3.11", "3.15" })
            {
                AddPythonReg(Registry.CurrentUser, @"SOFTWARE\Python\PythonCore\" + ver + @"\InstallPath", candidates);
                AddPythonReg(Registry.LocalMachine, @"SOFTWARE\Python\PythonCore\" + ver + @"\InstallPath", candidates);
            }

            // Python Install Manager (%LOCALAPPDATA%\Python\pythoncore-*)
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
                res.StatusText = "Найден Python " + rep.DetectedPythonVersion + " (без openWakeWord/XTTS — нужен 3.14)";
                res.ActionText = "Установить Python 3.14.0";
                res.DefaultChecked = true;
            }
            else
            {
                res.IsReady = false;
                res.StatusText = "Не найден";
                res.ActionText = "Установить Python 3.14.0";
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
            checks.Append("import importlib.util\nmissing=[]\n");
            foreach (string pair in pairs)
            {
                string[] parts = pair.Split(':');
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
                    if (!p.WaitForExit(10000))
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
            res.Title = "Зависимости и .venv (PySide6, AI, голос, боты)";

            string venvPy = Path.Combine(rep.TargetDir, ".venv", "Scripts", "python.exe");
            rep.VenvPythonPath = File.Exists(venvPy) ? venvPy : "";

            string probePy = !string.IsNullOrEmpty(rep.VenvPythonPath) ? rep.VenvPythonPath : rep.DetectedPython314Path;
            if (string.IsNullOrEmpty(probePy)) probePy = rep.DetectedAnyPythonPath;

            if (string.IsNullOrEmpty(probePy))
            {
                res.IsReady = false;
                res.StatusText = "Окружение .venv не создано";
                res.ActionText = "Создать .venv и установить";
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
                res.ActionText = "Создать .venv проекта";
                res.DefaultChecked = true;
            }
            else
            {
                res.IsReady = false;
                string preview = missing.Count <= 4 ? string.Join(", ", missing.ToArray()) : (missing.Count + " пакетов");
                res.StatusText = "Не хватает: " + preview;
                res.ActionText = "Доустановить в .venv";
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

            string[] candidates = new string[]
            {
                Path.Combine(rep.TargetDir, ".venv_tts", "Scripts", "python.exe"),
                Path.Combine(rep.TargetDir, "tts_venv", "Scripts", "python.exe"),
                Path.Combine(Directory.GetParent(rep.TargetDir) != null ? Directory.GetParent(rep.TargetDir).FullName : rep.TargetDir, "tts_models_sandbox", ".venv", "Scripts", "python.exe"),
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

            string gpuHint = rep.HasNvidiaGpu ? ("GPU: " + rep.GpuName) : "CPU-режим (GPU NVIDIA не найден)";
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
                res.ActionText = "Установить .venv_tts";
                res.DefaultChecked = true;
            }
            return res;
        }

        private static ComponentCheckResult CheckVoices(SystemAuditReport rep)
        {
            ComponentCheckResult res = new ComponentCheckResult();
            res.Key = "voices";
            res.Title = "Голоса Ноиры (XTTS-v2 Nova Hogarth + Silero v4)";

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
                res.ActionText = "Установить в voices\\";
                res.DefaultChecked = true;
            }
            return res;
        }

        private static ComponentCheckResult CheckFfmpeg(SystemAuditReport rep)
        {
            ComponentCheckResult res = new ComponentCheckResult();
            res.Key = "ffmpeg";
            res.Title = "FFmpeg (Discord-музыка и аудио)";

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
                res.StatusText = "Найден";
                res.ActionText = "Пропустить";
                res.DefaultChecked = false;
            }
            else
            {
                res.IsReady = false;
                res.StatusText = "Не найден в PATH и tools\\ffmpeg";
                res.ActionText = "Установить в tools\\ffmpeg";
                res.DefaultChecked = true;
            }
            return res;
        }

        private static ComponentCheckResult CheckLimaiLlm(SystemAuditReport rep)
        {
            ComponentCheckResult res = new ComponentCheckResult();
            res.Key = "limai_llm";
            res.Title = "Локальная LLM Limai (Qwen2.5-3B + llama-cpp-python, опционально)";

            string foundGguf = null;
            string[] modelDirs = new string[] {
                Path.Combine(rep.TargetDir, "models", "limai"),
                Path.Combine(rep.TargetDir, "Assistant", "models", "limai")
            };
            foreach (string mDir in modelDirs)
            {
                if (!Directory.Exists(mDir)) continue;
                string[] ggufs = Directory.GetFiles(mDir, "*.gguf", SearchOption.TopDirectoryOnly);
                if (ggufs.Length > 0)
                {
                    FileInfo fi = new FileInfo(ggufs[0]);
                    if (fi.Length > 50L * 1024L * 1024L)
                    {
                        foundGguf = ggufs[0];
                        break;
                    }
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
                res.StatusText = "GGUF найдена, но не установлен llama-cpp-python";
                res.ActionText = "Установить llama-cpp-python";
                res.DefaultChecked = true;
            }
            else
            {
                res.IsReady = false;
                res.StatusText = "Не установлена (опционально — без неё доступен Gemini API)";
                res.ActionText = "Установить Limai (Qwen2.5-3B)";
                res.DefaultChecked = false;
            }
            return res;
        }

        private static ComponentCheckResult CheckPostSetup(SystemAuditReport rep)
        {
            ComponentCheckResult res = new ComponentCheckResult();
            res.Key = "post";
            res.Title = "Настройка (.env, DAVE E2EE патч, ярлык)";

            bool hasEnv = File.Exists(Path.Combine(rep.TargetDir, ".env"));
            string desktop = Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
            bool hasLnk = File.Exists(Path.Combine(desktop, "NoiraLimai.lnk"));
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
                res.IsReady = false;
                res.StatusText = !hasApp ? "Требуется копирование файлов" : (!davePatched ? "Нужен патч DAVE / .env / ярлык" : "Требуется настройка .env/ярлыка");
                res.ActionText = "Выполнить";
                res.DefaultChecked = true;
            }
            return res;
        }

        public static void PrintReportText(SystemAuditReport rep)
        {
            Console.WriteLine("=== Диагностика NoiraLimai v3.0 ===");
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

        public static bool RunInstallation(SystemAuditReport rep, List<string> selectedKeys, Action<string> log, Action<int, string> progress)
        {
            string payload = PayloadDir(rep.SourceRoot);
            string target = rep.TargetDir;
            Directory.CreateDirectory(target);
            HashSet<string> todo = new HashSet<string>(selectedKeys);

            try
            {
                progress(5, "Подготовка установки...");
                log("Старт установки NoiraLimai v3.0 в: " + target);

                // 0. Копирование файлов приложения, если target != sourceRoot
                if (!PathsEqual(target, rep.SourceRoot))
                {
                    progress(10, "Копирование файлов NoiraLimai...");
                    CopyCleanAppFiles(rep.SourceRoot, target, log);
                }

                // 1. Visual C++ Redistributable
                if (todo.Contains("vcpp"))
                {
                    progress(18, "Установка Visual C++ Redistributable x64...");
                    InstallVcRedist(payload, log);
                }

                // 2. Python 3.14
                if (todo.Contains("python"))
                {
                    progress(30, "Установка Python 3.14.0 (64-bit)...");
                    InstallPython314(payload, rep, log);
                }

                string sysPy = !string.IsNullOrEmpty(rep.DetectedPython314Path) ? rep.DetectedPython314Path : rep.DetectedAnyPythonPath;
                if (string.IsNullOrEmpty(sysPy) || !File.Exists(sysPy))
                {
                    // Пересканируем после установки Python
                    ComponentCheckResult rePy = CheckPython(rep);
                    sysPy = !string.IsNullOrEmpty(rep.DetectedPython314Path) ? rep.DetectedPython314Path : rep.DetectedAnyPythonPath;
                }
                if (string.IsNullOrEmpty(sysPy) || !File.Exists(sysPy))
                {
                    log("[ОШИБКА] Не удалось найти Python после этапа установки.");
                    return false;
                }

                // 3. Основное окружение .venv и зависимости
                if (todo.Contains("core_deps"))
                {
                    progress(48, "Настройка .venv и установка зависимостей...");
                    InstallCoreDeps(payload, target, sysPy, rep, log);
                }

                // 4. Движок XTTS-v2 (.venv_tts)
                if (todo.Contains("tts_deps"))
                {
                    progress(65, "Установка движка синтеза речи (Coqui XTTS-v2)...");
                    InstallTtsDeps(payload, target, sysPy, rep, log);
                }

                // 5. Голоса Ноиры
                if (todo.Contains("voices"))
                {
                    progress(80, "Установка голосов Ноиры (XTTS-v2 + Silero v4)...");
                    InstallVoices(payload, target, rep, log);
                }

                // 6. FFmpeg
                if (todo.Contains("ffmpeg"))
                {
                    progress(85, "Установка FFmpeg...");
                    InstallFfmpeg(payload, target, log);
                }

                // 6.5. Локальная LLM Limai (опционально)
                if (todo.Contains("limai_llm"))
                {
                    progress(90, "Установка локальной LLM Limai (Qwen2.5-3B + llama-cpp-python)...");
                    InstallLimaiLlm(payload, target, rep, log);
                }

                // 7. Финальная настройка: DAVE patch, .env, лаунчер и ярлык
                if (todo.Contains("post"))
                {
                    progress(95, "Применение патчей, .env и создание ярлыка...");
                    RunPostSetup(target, rep, log);
                }
                else if (todo.Contains("core_deps"))
                {
                    string patchScript = Path.Combine(target, "apply_dave_patch.py");
                    string venvPy = Path.Combine(target, ".venv", "Scripts", "python.exe");
                    if (File.Exists(venvPy) && File.Exists(patchScript))
                    {
                        progress(95, "Применение патча DAVE E2EE (discord.py)...");
                        RunExec(venvPy, "\"" + patchScript + "\"", target, log);
                    }
                }

                progress(100, "Установка успешно завершена!");
                log("[OK] NoiraLimai v3.0 полностью готова к запуску!");
                return true;
            }
            catch (Exception ex)
            {
                log("[КРИТИЧЕСКАЯ ОШИБКА] " + ex.Message);
                return false;
            }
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

            string[] skipDirs = new string[] { "__pycache__", ".git", ".pytest_cache", ".ruff_cache", ".venv", ".venv_tts", "venv", "tts_cache", "payload", "dist", "build" };
            string[] skipFiles = new string[] { ".env", "assistant_settings.json", "config.json", "integrations_config.json", "scenarios.json", "todo_tasks.json", "app_index.json", "custom_commands.json", "auto_profiles.json", "local_playlists.json", "gmail_seen_ids.json", "discord_config.json", "authorized_users.json", "voice_config.json", "playlists.json", "bot_control_bridge.json", "discord_incoming.json", "discord_outgoing.json", "discord_activity.json", "bot_config.json", "control_bridge.json", "antigravity_bridge.json", "dialog_bridge.json", "tg_incoming.json", "tg_responses.json", "telegram_activity.json", "startup_debug.txt" };

            CopyDirectoryFiltered(copyFrom, dst, skipDirs, skipFiles);
        }

        private static void DownloadAndExtractAppFromGitHub(string dst, Action<string> log)
        {
            string tempRoot = Path.Combine(Path.GetTempPath(), "noira_gh_" + Guid.NewGuid().ToString("N").Substring(0, 8));
            string zipPath = Path.Combine(tempRoot, "repo.zip");
            string extractDir = Path.Combine(tempRoot, "extract");
            try
            {
                Directory.CreateDirectory(extractDir);
                string url = "https://github.com/inlaidmussel/NoiraLimai_Beta/archive/refs/heads/main.zip";
                log("Локальный payload не найден. Скачивание исходников NoiraLimai с GitHub...");
                DownloadFile(url, zipPath, log);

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

                string[] skipDirs = new string[] { "__pycache__", ".git", ".pytest_cache", ".ruff_cache", ".venv", ".venv_tts", "venv", "tts_cache", "payload", "dist", "build" };
                string[] skipFiles = new string[] { ".env", "assistant_settings.json", "config.json", "integrations_config.json", "scenarios.json", "todo_tasks.json", "app_index.json", "custom_commands.json", "auto_profiles.json", "gmail_seen_ids.json", "discord_config.json", "authorized_users.json", "voice_config.json", "playlists.json", "bot_control_bridge.json", "discord_incoming.json", "discord_outgoing.json", "discord_activity.json", "bot_config.json", "control_bridge.json", "antigravity_bridge.json" };
                CopyDirectoryFiltered(foundRoot, dst, skipDirs, skipFiles);
                log("Исходники NoiraLimai успешно загружены с GitHub.");
            }
            finally
            {
                try { if (Directory.Exists(tempRoot)) Directory.Delete(tempRoot, true); } catch { }
            }
        }

        private static void CopyDirectoryFiltered(string srcDir, string dstDir, string[] skipDirs, string[] skipFiles)
        {
            Directory.CreateDirectory(dstDir);
            foreach (string file in Directory.GetFiles(srcDir))
            {
                string name = Path.GetFileName(file);
                string low = name.ToLowerInvariant();
                if (low.EndsWith(".log") || low.EndsWith(".session") || low.EndsWith(".session-journal") || low.EndsWith(".pyc") || low.EndsWith(".lnk")) continue;
                bool blocked = false;
                foreach (string sf in skipFiles)
                {
                    if (string.Equals(low, sf, StringComparison.OrdinalIgnoreCase)) { blocked = true; break; }
                }
                if (blocked) continue;
                File.Copy(file, Path.Combine(dstDir, name), true);
            }
            foreach (string dir in Directory.GetDirectories(srcDir))
            {
                string name = Path.GetFileName(dir);
                bool blocked = false;
                foreach (string sd in skipDirs)
                {
                    if (string.Equals(name, sd, StringComparison.OrdinalIgnoreCase)) { blocked = true; break; }
                }
                if (blocked) continue;
                CopyDirectoryFiltered(dir, Path.Combine(dstDir, name), skipDirs, skipFiles);
            }
        }

        private static void DownloadFile(string url, string dest, Action<string> log)
        {
            Directory.CreateDirectory(Path.GetDirectoryName(dest));
            try { ServicePointManager.SecurityProtocol |= SecurityProtocolType.Tls12; } catch { }
            log("Скачивание: " + url);
            using (WebClient wc = new WebClient())
            {
                wc.Headers.Add("User-Agent", "NoiraLimaiSetup/3.0");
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
            // 0 = OK, 3010 = OK (перезагрузка желательна), 1638 = уже установлена более новая версия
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
                log("PyPI недоступен или оборвал соединение — переключаюсь на зеркало Tsinghua...");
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
                        log("Локальный ffmpeg.exe не найден в payload — установка через winget...");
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

        private static void RunPostSetup(string target, SystemAuditReport rep, Action<string> log)
        {
            string py = !string.IsNullOrEmpty(rep.VenvPythonPath) && File.Exists(rep.VenvPythonPath)
                ? rep.VenvPythonPath
                : (!string.IsNullOrEmpty(rep.DetectedPython314Path) ? rep.DetectedPython314Path : rep.DetectedAnyPythonPath);

            // 0. Сборка нативного лаунчера Assistant\NoiraLimai.exe (если отсутствует в GitHub-архиве)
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

            // 1. Патч DAVE E2EE
            string patchScript = Path.Combine(target, "apply_dave_patch.py");
            if (!string.IsNullOrEmpty(py) && File.Exists(patchScript))
            {
                log("Применение патча DAVE E2EE (discord.py)...");
                RunExec(py, "\"" + patchScript + "\"", target, log);
            }

            // 2. Создание .env из .env.example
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
                log("[OK] Создан .env на основе .env.example с путями к голосам.");
            }

            // 3. Ярлык на рабочий стол
            string scScript = Path.Combine(target, "Assistant", "create_desktop_shortcut.py");
            if (!string.IsNullOrEmpty(py) && File.Exists(scScript))
            {
                log("Создание ярлыка NoiraLimai на рабочем столе...");
                RunExec(py, "\"" + scScript + "\"", Path.Combine(target, "Assistant"), log);
            }
        }
    }

    static class NoiraTheme
    {
        public static readonly Color BgObsidian = Color.FromArgb(10, 11, 16);      // #0A0B10
        public static readonly Color BgCard = Color.FromArgb(18, 20, 30);          // #12141E
        public static readonly Color BgCardHover = Color.FromArgb(22, 24, 36);     // #161824
        public static readonly Color BgSurfaceDark = Color.FromArgb(11, 12, 18);   // #0B0C12
        public static readonly Color BgMuted = Color.FromArgb(25, 28, 41);         // #191C29
        public static readonly Color BgMutedHover = Color.FromArgb(33, 37, 54);    // #212536
        public static readonly Color BorderSubtle = Color.FromArgb(30, 34, 51);
        public static readonly Color BorderHighlight = Color.FromArgb(44, 49, 72);
        public static readonly Color PurpleStart = Color.FromArgb(124, 58, 237);   // #7C3AED
        public static readonly Color IndigoEnd = Color.FromArgb(99, 102, 241);     // #6366F1
        public static readonly Color PurpleGlow = Color.FromArgb(139, 92, 246);    // #8B5CF6
        public static readonly Color PurpleText = Color.FromArgb(167, 139, 250);   // #A78BFA
        public static readonly Color BlueStart = Color.FromArgb(59, 130, 246);     // #3B82F6
        public static readonly Color CyanCode = Color.FromArgb(56, 189, 248);      // #38BDF8
        public static readonly Color Emerald = Color.FromArgb(16, 185, 129);       // #10B981
        public static readonly Color EmeraldDark = Color.FromArgb(5, 150, 105);    // #059669
        public static readonly Color EmeraldText = Color.FromArgb(52, 211, 153);   // #34D399
        public static readonly Color AmberText = Color.FromArgb(251, 191, 36);     // #FBBF24
        public static readonly Color DangerRed = Color.FromArgb(239, 68, 68);      // #EF4444
        public static readonly Color TextPrimary = Color.FromArgb(248, 250, 252);  // #F8FAFC
        public static readonly Color TextMuted = Color.FromArgb(148, 163, 184);    // #94A3B8
        public static readonly Color TextSub = Color.FromArgb(107, 114, 128);      // #6B7280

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
    }

    public enum NoiraBtnStyle { Primary, Emerald, Secondary, TitleBar, TitleClose }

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
            this.SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer | ControlStyles.ResizeRedraw | ControlStyles.SupportsTransparentBackColor, true);
            this.Cursor = Cursors.Hand;
            this.ForeColor = NoiraTheme.TextPrimary;
            this.Font = new Font("Segoe UI", style == NoiraBtnStyle.TitleBar || style == NoiraBtnStyle.TitleClose ? 9.5f : 9.2f, style == NoiraBtnStyle.Primary || style == NoiraBtnStyle.Emerald ? FontStyle.Bold : FontStyle.Regular);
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
            Rectangle rc = new Rectangle(0, 0, Math.Max(1, this.Width - 1), Math.Max(1, this.Height - 1));

            if (_style == NoiraBtnStyle.TitleBar || _style == NoiraBtnStyle.TitleClose)
            {
                Color bg = NoiraTheme.BgObsidian;
                Color fg = NoiraTheme.TextMuted;
                if (_hover)
                {
                    bg = _style == NoiraBtnStyle.TitleClose ? NoiraTheme.DangerRed : NoiraTheme.BgMuted;
                    fg = Color.White;
                }
                using (SolidBrush br = new SolidBrush(bg)) g.FillRectangle(br, this.ClientRectangle);
                TextRenderer.DrawText(g, this.Text, this.Font, this.ClientRectangle, fg, TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter);
                return;
            }

            Color clearBg = this.Parent != null ? this.Parent.BackColor : NoiraTheme.BgObsidian;
            using (SolidBrush clr = new SolidBrush(clearBg)) g.FillRectangle(clr, this.ClientRectangle);

            using (GraphicsPath path = NoiraTheme.RoundedRect(rc, _radius))
            {
                if (!this.Enabled)
                {
                    using (SolidBrush disBr = new SolidBrush(Color.FromArgb(24, 27, 40))) g.FillPath(disBr, path);
                    using (Pen disPen = new Pen(NoiraTheme.BorderSubtle, 1f)) g.DrawPath(disPen, path);
                    TextRenderer.DrawText(g, this.Text, this.Font, rc, NoiraTheme.TextSub, TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter);
                    return;
                }

                if (_style == NoiraBtnStyle.Primary)
                {
                    Color c1 = _hover ? NoiraTheme.PurpleGlow : NoiraTheme.PurpleStart;
                    Color c2 = _hover ? NoiraTheme.PurpleStart : NoiraTheme.IndigoEnd;
                    if (_pressed) { c1 = Color.FromArgb(109, 40, 217); c2 = Color.FromArgb(79, 70, 229); }
                    using (LinearGradientBrush lgb = new LinearGradientBrush(rc, c1, c2, 15f)) g.FillPath(lgb, path);
                    TextRenderer.DrawText(g, this.Text, this.Font, rc, Color.White, TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter);
                }
                else if (_style == NoiraBtnStyle.Emerald)
                {
                    Color c1 = _hover ? Color.FromArgb(52, 211, 153) : NoiraTheme.Emerald;
                    Color c2 = _hover ? NoiraTheme.Emerald : NoiraTheme.EmeraldDark;
                    using (LinearGradientBrush lgb = new LinearGradientBrush(rc, c1, c2, 15f)) g.FillPath(lgb, path);
                    TextRenderer.DrawText(g, this.Text, this.Font, rc, Color.White, TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter);
                }
                else
                {
                    Color bg = _pressed ? NoiraTheme.BgMutedHover : (_hover ? NoiraTheme.BgMutedHover : NoiraTheme.BgMuted);
                    Color bd = _hover ? NoiraTheme.PurpleStart : NoiraTheme.BorderHighlight;
                    using (SolidBrush sb = new SolidBrush(bg)) g.FillPath(sb, path);
                    using (Pen pen = new Pen(bd, 1f)) g.DrawPath(pen, path);
                    TextRenderer.DrawText(g, this.Text, this.Font, rc, _hover ? Color.White : NoiraTheme.TextPrimary, TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter);
                }
            }
        }
    }

    public class NoiraProgressBar : Control
    {
        private int _value;
        public NoiraProgressBar()
        {
            this.SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer | ControlStyles.ResizeRedraw, true);
            this.Height = 8;
        }

        public int Value
        {
            get { return _value; }
            set { _value = Math.Max(0, Math.Min(100, value)); Invalidate(); }
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            Graphics g = e.Graphics;
            g.SmoothingMode = SmoothingMode.AntiAlias;
            using (SolidBrush bgClear = new SolidBrush(NoiraTheme.BgObsidian)) g.FillRectangle(bgClear, this.ClientRectangle);
            Rectangle track = new Rectangle(0, 0, Math.Max(4, this.Width - 1), Math.Max(4, this.Height - 1));
            int rad = Math.Max(2, track.Height / 2);
            using (GraphicsPath tPath = NoiraTheme.RoundedRect(track, rad))
            {
                using (SolidBrush trBr = new SolidBrush(NoiraTheme.BgSurfaceDark)) g.FillPath(trBr, tPath);
                using (Pen bdPen = new Pen(NoiraTheme.BorderSubtle, 1f)) g.DrawPath(bdPen, tPath);
            }
            if (_value > 0)
            {
                int fillW = Math.Max(rad * 2 + 2, (int)Math.Round((this.Width - 1) * (_value / 100.0)));
                fillW = Math.Min(this.Width - 1, fillW);
                Rectangle chunk = new Rectangle(0, 0, fillW, Math.Max(4, this.Height - 1));
                using (GraphicsPath cPath = NoiraTheme.RoundedRect(chunk, rad))
                using (LinearGradientBrush lgb = new LinearGradientBrush(chunk, NoiraTheme.BlueStart, NoiraTheme.PurpleGlow, 0f))
                {
                    g.FillPath(lgb, cPath);
                }
            }
        }
    }

    public class NoiraComponentCard : Control
    {
        private ComponentCheckResult _comp;
        private bool _checked;
        private bool _hover;
        public event EventHandler CheckedChanged;

        public NoiraComponentCard(ComponentCheckResult comp)
        {
            _comp = comp;
            _checked = comp.DefaultChecked;
            this.SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer | ControlStyles.ResizeRedraw, true);
            this.Cursor = Cursors.Hand;
            this.Height = 46;
            this.Font = new Font("Segoe UI", 9.2f);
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
            using (SolidBrush clr = new SolidBrush(NoiraTheme.BgObsidian)) g.FillRectangle(clr, this.ClientRectangle);

            Rectangle rc = new Rectangle(0, 1, Math.Max(10, this.Width - 1), Math.Max(10, this.Height - 3));
            Color bg = _hover ? NoiraTheme.BgCardHover : NoiraTheme.BgCard;
            Color bd = _checked ? Color.FromArgb(124, 58, 237) : (_hover ? NoiraTheme.BorderHighlight : NoiraTheme.BorderSubtle);

            using (GraphicsPath cardPath = NoiraTheme.RoundedRect(rc, 10))
            {
                using (SolidBrush sb = new SolidBrush(bg)) g.FillPath(sb, cardPath);
                using (Pen pen = new Pen(bd, _checked ? 1.2f : 1f)) g.DrawPath(pen, cardPath);
            }

            // Custom rounded checkbox (18x18)
            Rectangle chkRect = new Rectangle(14, (this.Height - 18) / 2, 18, 18);
            using (GraphicsPath chkPath = NoiraTheme.RoundedRect(chkRect, 5))
            {
                if (_checked)
                {
                    using (LinearGradientBrush cbg = new LinearGradientBrush(chkRect, NoiraTheme.PurpleStart, NoiraTheme.IndigoEnd, 45f))
                        g.FillPath(cbg, chkPath);
                    using (Pen chkPen = new Pen(Color.White, 2f))
                    {
                        chkPen.StartCap = LineCap.Round;
                        chkPen.EndCap = LineCap.Round;
                        chkPen.LineJoin = LineJoin.Round;
                        g.DrawLines(chkPen, new Point[] {
                            new Point(chkRect.X + 4, chkRect.Y + 9),
                            new Point(chkRect.X + 8, chkRect.Y + 13),
                            new Point(chkRect.X + 14, chkRect.Y + 5)
                        });
                    }
                }
                else
                {
                    using (SolidBrush ub = new SolidBrush(NoiraTheme.BgSurfaceDark)) g.FillPath(ub, chkPath);
                    using (Pen up = new Pen(_hover ? NoiraTheme.PurpleGlow : NoiraTheme.BorderHighlight, 1.2f)) g.DrawPath(up, chkPath);
                }
            }

            // Title + Substatus
            int badgeW = 132;
            int textX = 44;
            int textW = Math.Max(120, this.Width - textX - badgeW - 24);
            Rectangle titleRect = new Rectangle(textX, 5, textW, 19);
            Rectangle statusRect = new Rectangle(textX, 23, textW, 17);
            using (Font tf = new Font("Segoe UI", 9.3f, FontStyle.Bold))
            using (Font sf = new Font("Segoe UI", 8.2f, FontStyle.Regular))
            {
                TextRenderer.DrawText(g, _comp.Title, tf, titleRect, NoiraTheme.TextPrimary, TextFormatFlags.Left | TextFormatFlags.VerticalCenter | TextFormatFlags.EndEllipsis);
                TextRenderer.DrawText(g, _comp.StatusText, sf, statusRect, NoiraTheme.TextMuted, TextFormatFlags.Left | TextFormatFlags.VerticalCenter | TextFormatFlags.EndEllipsis);
            }

            // Right Status Pill Badge
            Rectangle badgeRect = new Rectangle(this.Width - badgeW - 14, (this.Height - 24) / 2, badgeW, 24);
            Color pillBg = _comp.IsReady ? Color.FromArgb(14, 34, 32) : Color.FromArgb(30, 22, 52);
            Color pillBd = _comp.IsReady ? Color.FromArgb(24, 75, 60) : Color.FromArgb(88, 49, 168);
            Color pillFg = _comp.IsReady ? NoiraTheme.EmeraldText : NoiraTheme.PurpleText;
            string pillText = _checked ? _comp.ActionText : (_comp.IsReady ? "✓ Готово" : "Пропустить");
            if (_checked && !_comp.IsReady)
            {
                pillBg = Color.FromArgb(35, 24, 64);
                pillBd = Color.FromArgb(124, 58, 237);
                pillFg = Color.FromArgb(196, 181, 253);
            }
            using (GraphicsPath bp = NoiraTheme.RoundedRect(badgeRect, 12))
            {
                using (SolidBrush bsb = new SolidBrush(pillBg)) g.FillPath(bsb, bp);
                using (Pen bpen = new Pen(pillBd, 1f)) g.DrawPath(bpen, bp);
            }
            using (Font bf = new Font("Segoe UI", 7.8f, FontStyle.Bold))
            {
                TextRenderer.DrawText(g, pillText, bf, badgeRect, pillFg, TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter | TextFormatFlags.EndEllipsis);
            }
        }
    }

    public class SetupForm : Form
    {
        private string _customTarget;
        private SystemAuditReport _report;
        private TextBox _pathBox;
        private NoiraButton _browseBtn;
        private NoiraButton _rescanBtn;
        private Panel _cardsPanel;
        private List<NoiraComponentCard> _cards = new List<NoiraComponentCard>();
        private Label _osPillLbl;
        private Label _gpuPillLbl;
        private NoiraProgressBar _progressBar;
        private Label _phaseLabel;
        private TextBox _logBox;
        private NoiraButton _installBtn;
        private NoiraButton _launchBtn;
        private NoiraButton _closeBtn;
        private bool _installing;
        private Point _dragStart;
        private bool _dragging;

        public SetupForm(string customTarget)
        {
            _customTarget = customTarget;
            InitializeUi();
            string srcRoot = InstallerEngine.ResolveSourceRoot();
            _pathBox.Text = InstallerEngine.ResolveDefaultTargetDir(srcRoot, _customTarget);
            this.Shown += delegate { RunAuditToUi(); };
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
            using (Pen borderPen = new Pen(NoiraTheme.BorderSubtle, 1f))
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
            this.Text = "NoiraLimai v3.0 — Мастер установки";
            this.Size = new Size(880, 740);
            this.StartPosition = FormStartPosition.CenterScreen;
            this.BackColor = NoiraTheme.BgObsidian;
            this.ForeColor = NoiraTheme.TextPrimary;
            this.Font = new Font("Segoe UI", 9.5f);
            this.DoubleBuffered = true;

            string ico = Path.Combine(InstallerEngine.ResolveSourceRoot(), "Assistant", "nl_assistant.ico");
            if (File.Exists(ico))
            {
                try { this.Icon = new Icon(ico); } catch { }
            }

            // 1. Custom Frameless TitleBar (#0A0B10)
            Panel titleBar = new Panel { Location = new Point(1, 1), Size = new Size(this.Width - 2, 34), BackColor = NoiraTheme.BgObsidian };
            titleBar.Paint += delegate(object s, PaintEventArgs e)
            {
                using (Pen p = new Pen(NoiraTheme.BorderSubtle, 1f)) e.Graphics.DrawLine(p, 0, titleBar.Height - 1, titleBar.Width, titleBar.Height - 1);
            };
            Label titleTxt = new Label
            {
                Text = "NoiraLimai PC Control v3.0  •  Мастер установки",
                Location = new Point(16, 8),
                AutoSize = true,
                ForeColor = NoiraTheme.TextMuted,
                Font = new Font("Segoe UI", 8.8f, FontStyle.Bold),
                BackColor = NoiraTheme.BgObsidian
            };
            NoiraButton minBtn = new NoiraButton("—", NoiraBtnStyle.TitleBar, 0) { Location = new Point(titleBar.Width - 90, 0), Size = new Size(44, 33) };
            NoiraButton topCloseBtn = new NoiraButton("✕", NoiraBtnStyle.TitleClose, 0) { Location = new Point(titleBar.Width - 46, 0), Size = new Size(46, 33) };
            minBtn.Click += delegate { this.WindowState = FormWindowState.Minimized; };
            topCloseBtn.Click += delegate { this.Close(); };
            AttachDrag(titleBar);
            AttachDrag(titleTxt);
            titleBar.Controls.Add(titleTxt);
            titleBar.Controls.Add(minBtn);
            titleBar.Controls.Add(topCloseBtn);
            this.Controls.Add(titleBar);

            // 2. Brand Header (NL Gradient Badge + Title + OS/GPU Pills)
            Panel brandPanel = new Panel { Location = new Point(22, 46), Size = new Size(this.Width - 44, 52), BackColor = NoiraTheme.BgObsidian };
            Panel nlBadge = new Panel { Location = new Point(0, 6), Size = new Size(40, 40), BackColor = NoiraTheme.BgObsidian };
            nlBadge.Paint += delegate(object s, PaintEventArgs e)
            {
                Graphics g = e.Graphics;
                g.SmoothingMode = SmoothingMode.AntiAlias;
                g.TextRenderingHint = TextRenderingHint.ClearTypeGridFit;
                Rectangle rc = new Rectangle(0, 0, 39, 39);
                using (GraphicsPath gp = NoiraTheme.RoundedRect(rc, 10))
                using (LinearGradientBrush lgb = new LinearGradientBrush(rc, NoiraTheme.PurpleStart, NoiraTheme.IndigoEnd, 45f))
                {
                    g.FillPath(lgb, gp);
                }
                using (Font nf = new Font("Segoe UI", 12.5f, FontStyle.Bold))
                {
                    TextRenderer.DrawText(g, "NL", nf, rc, Color.White, TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter);
                }
            };
            Label brandName = new Label { Text = "Noiralimai", Location = new Point(52, 5), AutoSize = true, ForeColor = NoiraTheme.TextPrimary, Font = new Font("Segoe UI", 13.5f, FontStyle.Bold) };
            Label brandSub = new Label { Text = "Автоматическая проверка ПК и доустановка недостающих компонентов", Location = new Point(53, 29), AutoSize = true, ForeColor = NoiraTheme.TextSub, Font = new Font("Segoe UI", 8.6f) };

            _osPillLbl = new Label
            {
                Location = new Point(500, 3),
                Size = new Size(334, 21),
                TextAlign = ContentAlignment.MiddleRight,
                ForeColor = NoiraTheme.EmeraldText,
                Font = new Font("Segoe UI", 8.3f, FontStyle.Bold),
                Text = "ОС: Сканирование..."
            };
            _gpuPillLbl = new Label
            {
                Location = new Point(500, 26),
                Size = new Size(334, 20),
                TextAlign = ContentAlignment.MiddleRight,
                ForeColor = NoiraTheme.PurpleText,
                Font = new Font("Segoe UI", 8.2f, FontStyle.Regular),
                Text = "GPU / TTS: Определение..."
            };
            AttachDrag(brandPanel);
            brandPanel.Controls.Add(nlBadge);
            brandPanel.Controls.Add(brandName);
            brandPanel.Controls.Add(brandSub);
            brandPanel.Controls.Add(_osPillLbl);
            brandPanel.Controls.Add(_gpuPillLbl);
            this.Controls.Add(brandPanel);

            // 3. Path Card (#12141E)
            Panel pathCard = new Panel { Location = new Point(22, 106), Size = new Size(this.Width - 44, 58), BackColor = NoiraTheme.BgObsidian };
            pathCard.Paint += delegate(object s, PaintEventArgs e)
            {
                e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
                Rectangle rc = new Rectangle(0, 0, pathCard.Width - 1, pathCard.Height - 1);
                using (GraphicsPath gp = NoiraTheme.RoundedRect(rc, 12))
                {
                    using (SolidBrush sb = new SolidBrush(NoiraTheme.BgCard)) e.Graphics.FillPath(sb, gp);
                    using (Pen pen = new Pen(NoiraTheme.BorderSubtle, 1f)) e.Graphics.DrawPath(pen, gp);
                }
            };
            Label pathLbl = new Label { Text = "ПАПКА УСТАНОВКИ", Location = new Point(16, 7), AutoSize = true, ForeColor = NoiraTheme.TextSub, Font = new Font("Segoe UI", 7.4f, FontStyle.Bold), BackColor = NoiraTheme.BgCard };
            Panel inputWrap = new Panel { Location = new Point(16, 25), Size = new Size(588, 25), BackColor = NoiraTheme.BgCard };
            inputWrap.Paint += delegate(object s, PaintEventArgs e)
            {
                e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
                Rectangle rc = new Rectangle(0, 0, inputWrap.Width - 1, inputWrap.Height - 1);
                using (GraphicsPath gp = NoiraTheme.RoundedRect(rc, 6))
                {
                    using (SolidBrush sb = new SolidBrush(NoiraTheme.BgSurfaceDark)) e.Graphics.FillPath(sb, gp);
                    using (Pen pen = new Pen(NoiraTheme.BorderHighlight, 1f)) e.Graphics.DrawPath(pen, gp);
                }
            };
            _pathBox = new TextBox
            {
                Location = new Point(8, 4),
                Width = 572,
                BackColor = NoiraTheme.BgSurfaceDark,
                ForeColor = NoiraTheme.TextPrimary,
                BorderStyle = BorderStyle.None,
                Font = new Font("Segoe UI", 9.0f)
            };
            inputWrap.Controls.Add(_pathBox);
            _browseBtn = new NoiraButton("Обзор...", NoiraBtnStyle.Secondary, 7) { Location = new Point(614, 23), Size = new Size(96, 28) };
            _rescanBtn = new NoiraButton("Проверить", NoiraBtnStyle.Secondary, 7) { Location = new Point(718, 23), Size = new Size(102, 28) };
            _browseBtn.Click += OnBrowse;
            _rescanBtn.Click += delegate { RunAuditToUi(); };
            pathCard.Controls.Add(pathLbl);
            pathCard.Controls.Add(inputWrap);
            pathCard.Controls.Add(_browseBtn);
            pathCard.Controls.Add(_rescanBtn);
            this.Controls.Add(pathCard);

            // 4. Component Cards Container
            _cardsPanel = new Panel
            {
                Location = new Point(22, 174),
                Size = new Size(this.Width - 44, 338),
                BackColor = NoiraTheme.BgObsidian,
                AutoScroll = true
            };
            this.Controls.Add(_cardsPanel);

            // 5. Progress Section
            _phaseLabel = new Label
            {
                Location = new Point(24, 520),
                Size = new Size(this.Width - 48, 18),
                ForeColor = NoiraTheme.TextMuted,
                Font = new Font("Segoe UI", 8.8f),
                Text = "Подготовка диагностики..."
            };
            _progressBar = new NoiraProgressBar { Location = new Point(22, 542), Size = new Size(this.Width - 44, 8) };
            this.Controls.Add(_phaseLabel);
            this.Controls.Add(_progressBar);

            // 6. Diagnostic Log Terminal (#0B0C12)
            Panel logWrap = new Panel { Location = new Point(22, 558), Size = new Size(this.Width - 44, 114), BackColor = NoiraTheme.BgObsidian };
            logWrap.Paint += delegate(object s, PaintEventArgs e)
            {
                e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
                Rectangle rc = new Rectangle(0, 0, logWrap.Width - 1, logWrap.Height - 1);
                using (GraphicsPath gp = NoiraTheme.RoundedRect(rc, 10))
                {
                    using (SolidBrush sb = new SolidBrush(NoiraTheme.BgSurfaceDark)) e.Graphics.FillPath(sb, gp);
                    using (Pen pen = new Pen(NoiraTheme.BorderSubtle, 1f)) e.Graphics.DrawPath(pen, gp);
                }
            };
            _logBox = new TextBox
            {
                Location = new Point(10, 8),
                Size = new Size(logWrap.Width - 20, logWrap.Height - 16),
                Multiline = true,
                ReadOnly = true,
                ScrollBars = ScrollBars.None,
                BackColor = NoiraTheme.BgSurfaceDark,
                ForeColor = NoiraTheme.CyanCode,
                Font = new Font("Consolas", 8.5f),
                BorderStyle = BorderStyle.None
            };
            logWrap.Controls.Add(_logBox);
            this.Controls.Add(logWrap);

            // 7. Footer Actions
            Panel footer = new Panel { Location = new Point(1, this.Height - 58), Size = new Size(this.Width - 2, 57), BackColor = NoiraTheme.BgObsidian };
            footer.Paint += delegate(object s, PaintEventArgs e)
            {
                using (Pen p = new Pen(NoiraTheme.BorderSubtle, 1f)) e.Graphics.DrawLine(p, 0, 0, footer.Width, 0);
            };
            Label footerNote = new Label
            {
                Text = "Windows 10  •  Локальный XTTS-v2 (рекомендуется GPU NVIDIA)",
                Location = new Point(22, 20),
                AutoSize = true,
                ForeColor = NoiraTheme.TextSub,
                Font = new Font("Segoe UI", 8.2f)
            };
            _launchBtn = new NoiraButton("Запустить NoiraLimai", NoiraBtnStyle.Emerald, 9) { Location = new Point(360, 11), Size = new Size(168, 35), Visible = false };
            _installBtn = new NoiraButton("Установить", NoiraBtnStyle.Primary, 9) { Location = new Point(538, 11), Size = new Size(204, 35) };
            _closeBtn = new NoiraButton("Закрыть", NoiraBtnStyle.Secondary, 9) { Location = new Point(750, 11), Size = new Size(106, 35) };

            _installBtn.Click += OnInstallClick;
            _launchBtn.Click += OnLaunchClick;
            _closeBtn.Click += delegate { this.Close(); };

            footer.Controls.Add(footerNote);
            footer.Controls.Add(_launchBtn);
            footer.Controls.Add(_installBtn);
            footer.Controls.Add(_closeBtn);
            this.Controls.Add(footer);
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
                    RunAuditToUi();
                }
            }
        }

        private void RunAuditToUi()
        {
            if (_installing) return;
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
                this.BeginInvoke(new Action(delegate()
                {
                    if (this.IsDisposed) return;
                    ApplyAuditReportToUi(rep, target);
                    _rescanBtn.Enabled = true;
                    _installBtn.Enabled = true;
                }));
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
            _installBtn.Text = selectedCount > 0 ? ("Установить (" + selectedCount + ")") : "Выполнено • Перепроверить";
        }

        private void ApplyAuditReportToUi(SystemAuditReport rep, string target)
        {
            _report = rep;
            _osPillLbl.ForeColor = _report.IsWindows10 ? NoiraTheme.EmeraldText : NoiraTheme.AmberText;
            _osPillLbl.Text = (_report.IsWindows10 ? "✓ " : "⚠ ") + _report.OsName;
            _gpuPillLbl.ForeColor = _report.HasNvidiaGpu ? NoiraTheme.PurpleText : NoiraTheme.TextMuted;
            _gpuPillLbl.Text = _report.HasNvidiaGpu ? ("GPU: " + _report.GpuName + " (CUDA)") : "GPU NVIDIA не найден (CPU / Edge-TTS)";

            _cardsPanel.SuspendLayout();
            _cardsPanel.Controls.Clear();
            _cards.Clear();
            int y = 0;
            int needCount = 0;
            foreach (ComponentCheckResult c in _report.Components)
            {
                NoiraComponentCard card = new NoiraComponentCard(c);
                card.Location = new Point(0, y);
                card.Width = _cardsPanel.Width - 4;
                card.CheckedChanged += delegate { RefreshInstallButtonState(); };
                _cardsPanel.Controls.Add(card);
                _cards.Add(card);
                y += 48;
                if (c.DefaultChecked) needCount++;
            }
            _cardsPanel.ResumeLayout();

            RefreshInstallButtonState();
            _phaseLabel.Text = needCount > 0 ? "Готово к установке. Отмечены только недостающие компоненты." : "Все компоненты найдены на компьютере.";
            bool appReady = File.Exists(Path.Combine(target, "Assistant", "NoiraLimai.exe")) && File.Exists(Path.Combine(target, ".venv", "Scripts", "python.exe"));
            _launchBtn.Visible = appReady && needCount == 0;
            AppendLog("Диагностика завершена. Не хватает компонентов: " + needCount + " из " + _report.Components.Count);
        }

        private void AppendLog(string msg)
        {
            if (this.InvokeRequired)
            {
                this.BeginInvoke(new Action<string>(AppendLog), msg);
                return;
            }
            _logBox.AppendText(DateTime.Now.ToString("[HH:mm:ss] ") + msg + Environment.NewLine);
            if (_logBox.Lines.Length > 6 && _logBox.ScrollBars != ScrollBars.Vertical)
            {
                _logBox.ScrollBars = ScrollBars.Vertical;
            }
        }

        private void UpdateProgress(int pct, string phase)
        {
            if (this.InvokeRequired)
            {
                this.BeginInvoke(new Action<int, string>(UpdateProgress), pct, phase);
                return;
            }
            _progressBar.Value = Math.Max(0, Math.Min(100, pct));
            _phaseLabel.Text = phase;
        }

        private void OnInstallClick(object sender, EventArgs e)
        {
            if (_installing) return;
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
            _installing = true;
            _installBtn.Enabled = false;
            _rescanBtn.Enabled = false;
            _browseBtn.Enabled = false;
            foreach (NoiraComponentCard card in _cards) card.Enabled = false;

            Thread t = new Thread(delegate()
            {
                bool ok = InstallerEngine.RunInstallation(_report, selected, AppendLog, UpdateProgress);
                this.BeginInvoke(new Action(delegate()
                {
                    _installing = false;
                    _installBtn.Enabled = true;
                    _rescanBtn.Enabled = true;
                    _browseBtn.Enabled = true;
                    RunAuditToUi();
                    if (ok)
                    {
                        MessageBox.Show("Установка NoiraLimai v3.0 успешно завершена!", "NoiraLimai Setup", MessageBoxButtons.OK, MessageBoxIcon.Information);
                    }
                    else
                    {
                        MessageBox.Show("Во время установки возникла ошибка. Подробности смотрите в журнале ниже.", "NoiraLimai Setup", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                    }
                }));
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
