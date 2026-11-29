using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Text;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

[assembly: System.Reflection.AssemblyTitle("NoiraLimai")]
[assembly: System.Reflection.AssemblyDescription("NoiraLimai — Помощница для ПК v2.1")]
[assembly: System.Reflection.AssemblyCompany("NoiraLimai")]
[assembly: System.Reflection.AssemblyProduct("NoiraLimai")]
[assembly: System.Reflection.AssemblyCopyright("Copyright © 2026 NoiraLimai")]
[assembly: System.Reflection.AssemblyFileVersion("2.1.0.0")]
[assembly: System.Reflection.AssemblyVersion("2.1.0.0")]

namespace NoiraLimai
{
    internal sealed class NoiraSplashForm : Form
    {
        private readonly string _statusFilePath;
        private readonly EventWaitHandle _closeEvent;
        private readonly Process _parentProcess;
        private readonly Image _logoImage;
        private readonly System.Windows.Forms.Timer _animTimer;
        private readonly Stopwatch _uptime;

        private string _stageText = "Инициализация среды и библиотек...";
        private double _currentPct = 4.0;
        private double _targetPct = 14.0;
        private float _shimmerPos = -0.35f;
        private bool _closingOut = false;
        private float _dpiScale = 1.0f;

        public NoiraSplashForm(string assistantDir, string rootDir, string statusFilePath, EventWaitHandle closeEvent, Process parentProcess = null)
        {
            _statusFilePath = statusFilePath;
            _closeEvent = closeEvent;
            _parentProcess = parentProcess;
            _uptime = Stopwatch.StartNew();
            _logoImage = LoadLogoImage(assistantDir, rootDir);

            try
            {
                using (Graphics gr = this.CreateGraphics())
                {
                    if (gr.DpiX > 96f) _dpiScale = gr.DpiX / 96.0f;
                }
            }
            catch { _dpiScale = 1.0f; }

            this.FormBorderStyle = FormBorderStyle.None;
            this.StartPosition = FormStartPosition.CenterScreen;
            this.ShowInTaskbar = false;
            this.TopMost = true;
            this.Size = new Size((int)Math.Round(490 * _dpiScale), (int)Math.Round(268 * _dpiScale));
            this.BackColor = Color.FromArgb(9, 10, 15);
            this.Opacity = 0.0;
            this.DoubleBuffered = true;
            this.SetStyle(
                ControlStyles.AllPaintingInWmPaint |
                ControlStyles.UserPaint |
                ControlStyles.OptimizedDoubleBuffer,
                true
            );

            try
            {
                string icoPath = Path.Combine(assistantDir, "nl_assistant.ico");
                if (File.Exists(icoPath))
                {
                    this.Icon = new Icon(icoPath);
                }
            }
            catch { }

            ApplyRoundedRegion((int)Math.Round(18 * _dpiScale));

            _animTimer = new System.Windows.Forms.Timer();
            _animTimer.Interval = 35;
            _animTimer.Tick += OnAnimTick;
            _animTimer.Start();
        }

        private static Image LoadLogoImage(string assistantDir, string rootDir)
        {
            string[] candidates = new string[]
            {
                Path.Combine(assistantDir, "icon.png"),
                Path.Combine(rootDir, "icon.png"),
                Path.Combine(assistantDir, "nl_assistant.ico"),
                Path.Combine(rootDir, "nl_assistant.ico"),
            };
            foreach (string path in candidates)
            {
                try
                {
                    if (!File.Exists(path)) continue;
                    if (path.EndsWith(".ico", StringComparison.OrdinalIgnoreCase))
                    {
                        using (Icon ic = new Icon(path, 128, 128))
                        {
                            return ic.ToBitmap();
                        }
                    }
                    using (FileStream fs = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite))
                    {
                        return Image.FromStream(fs);
                    }
                }
                catch { }
            }
            return null;
        }

        private void ApplyRoundedRegion(int radius)
        {
            try
            {
                using (GraphicsPath gp = CreateRoundedRect(new Rectangle(0, 0, this.Width, this.Height), radius))
                {
                    this.Region = new Region(gp);
                }
            }
            catch { }
        }

        private static GraphicsPath CreateRoundedRect(Rectangle bounds, int radius)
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

        private void ReadExternalStatus()
        {
            if (string.IsNullOrEmpty(_statusFilePath)) return;
            try
            {
                if (!File.Exists(_statusFilePath)) return;
                string raw;
                using (FileStream fs = new FileStream(_statusFilePath, FileMode.Open, FileAccess.Read, FileShare.ReadWrite))
                using (StreamReader sr = new StreamReader(fs, Encoding.UTF8))
                {
                    raw = sr.ReadToEnd();
                }
                if (string.IsNullOrEmpty(raw)) return;
                int sep = raw.IndexOf('|');
                if (sep > 0)
                {
                    int pct;
                    if (int.TryParse(raw.Substring(0, sep).Trim(), out pct))
                    {
                        if (pct > _targetPct) _targetPct = Math.Min(100.0, pct);
                    }
                    string msg = raw.Substring(sep + 1).Trim();
                    if (!string.IsNullOrEmpty(msg)) _stageText = msg;
                }
            }
            catch { }
        }

        private void OnAnimTick(object sender, EventArgs e)
        {
            if (!_closingOut)
            {
                if (this.Opacity < 1.0)
                {
                    this.Opacity = Math.Min(1.0, this.Opacity + 0.16);
                }

                ReadExternalStatus();

                // Плавное движение базового прогресса, чтобы окно не казалось зависшим на холодном импорте
                if (_targetPct < 24.0 && _uptime.ElapsedMilliseconds > 450)
                {
                    _targetPct = Math.Min(24.0, _targetPct + 0.35);
                }
                _currentPct += (_targetPct - _currentPct) * 0.24;
                if (Math.Abs(_targetPct - _currentPct) < 0.3) _currentPct = _targetPct;

                _shimmerPos += 0.045f;
                if (_shimmerPos > 1.35f) _shimmerPos = -0.35f;

                bool readySignal = false;
                bool parentExited = false;
                try { readySignal = (_closeEvent != null && _closeEvent.WaitOne(0)); } catch { }
                try { parentExited = (_parentProcess != null && _parentProcess.HasExited); } catch { }

                if (!readySignal && !parentExited && _uptime.ElapsedMilliseconds > 28000 && _targetPct < 90.0)
                {
                    _stageText = "Почти готово, выполняется запуск интерфейса...";
                }

                if (readySignal || parentExited || _uptime.ElapsedMilliseconds > 90000)
                {
                    _targetPct = 100.0;
                    _currentPct = 100.0;
                    if (readySignal) _stageText = "Готово! Открываю NoiraLimai...";
                    _closingOut = true;
                }
            }
            else
            {
                this.Opacity = Math.Max(0.0, this.Opacity - 0.18);
                if (this.Opacity <= 0.02)
                {
                    _animTimer.Stop();
                    this.Close();
                    return;
                }
            }

            this.Invalidate();
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            Graphics g = e.Graphics;
            g.SmoothingMode = SmoothingMode.AntiAlias;
            g.TextRenderingHint = TextRenderingHint.ClearTypeGridFit;
            g.InterpolationMode = InterpolationMode.HighQualityBicubic;
            g.ScaleTransform(_dpiScale, _dpiScale);

            const int baseW = 490;
            const int baseH = 268;

            Rectangle fullRect = new Rectangle(0, 0, baseW, baseH);
            using (LinearGradientBrush bgBrush = new LinearGradientBrush(
                fullRect,
                Color.FromArgb(9, 10, 16),
                Color.FromArgb(17, 20, 34),
                135f
            ))
            {
                g.FillRectangle(bgBrush, fullRect);
            }

            // Мягкое фиолетовое свечение за логотипом
            using (GraphicsPath glowPath = new GraphicsPath())
            {
                glowPath.AddEllipse(18, 22, 165, 165);
                using (PathGradientBrush pgb = new PathGradientBrush(glowPath))
                {
                    pgb.CenterColor = Color.FromArgb(58, 124, 58, 237);
                    pgb.SurroundColors = new Color[] { Color.FromArgb(0, 124, 58, 237) };
                    g.FillPath(pgb, glowPath);
                }
            }

            // Внешняя рамка карточки
            using (GraphicsPath borderPath = CreateRoundedRect(new Rectangle(1, 1, baseW - 3, baseH - 3), 17))
            using (Pen borderPen = new Pen(Color.FromArgb(46, 53, 79), 1.2f))
            {
                g.DrawPath(borderPen, borderPath);
            }

            // Иконка в скруглённой подложке
            Rectangle iconBox = new Rectangle(38, 52, 92, 92);
            using (GraphicsPath iconBgPath = CreateRoundedRect(iconBox, 22))
            using (SolidBrush iconBg = new SolidBrush(Color.FromArgb(20, 23, 38)))
            using (Pen iconRing = new Pen(Color.FromArgb(120, 139, 92, 246), 1.4f))
            {
                g.FillPath(iconBg, iconBgPath);
                g.DrawPath(iconRing, iconBgPath);
                if (_logoImage != null)
                {
                    g.SetClip(iconBgPath);
                    g.DrawImage(_logoImage, new Rectangle(iconBox.X + 4, iconBox.Y + 4, iconBox.Width - 8, iconBox.Height - 8));
                    g.ResetClip();
                }
            }

            // Заголовок и версия
            using (Font titleFont = new Font("Segoe UI", 29f, FontStyle.Bold, GraphicsUnit.Pixel))
            using (SolidBrush titleBrush = new SolidBrush(Color.FromArgb(248, 250, 252)))
            {
                g.DrawString("NoiraLimai", titleFont, titleBrush, 152f, 52f);
            }

            Rectangle badgeRect = new Rectangle(322, 60, 56, 24);
            using (GraphicsPath badgePath = CreateRoundedRect(badgeRect, 12))
            using (LinearGradientBrush badgeBg = new LinearGradientBrush(
                badgeRect,
                Color.FromArgb(124, 58, 237),
                Color.FromArgb(99, 102, 241),
                0f
            ))
            using (Font badgeFont = new Font("Segoe UI", 11.5f, FontStyle.Bold, GraphicsUnit.Pixel))
            using (SolidBrush badgeText = new SolidBrush(Color.White))
            using (StringFormat sf = new StringFormat() { Alignment = StringAlignment.Center, LineAlignment = StringAlignment.Center })
            {
                g.FillPath(badgeBg, badgePath);
                g.DrawString("v2.1", badgeFont, badgeText, badgeRect, sf);
            }

            using (Font subFont = new Font("Segoe UI", 13.5f, FontStyle.Regular, GraphicsUnit.Pixel))
            using (SolidBrush subBrush = new SolidBrush(Color.FromArgb(148, 163, 184)))
            {
                g.DrawString("Персональная умная ИИ-помощница для Windows", subFont, subBrush, 155f, 96f);
            }

            using (Font noteFont = new Font("Segoe UI", 11.5f, FontStyle.Regular, GraphicsUnit.Pixel))
            using (SolidBrush noteBrush = new SolidBrush(Color.FromArgb(100, 116, 139)))
            {
                g.DrawString("Запускаю приложение — окно откроется автоматически...", noteFont, noteBrush, 155f, 122f);
            }

            // Этап загрузки и проценты
            int pctInt = Math.Max(0, Math.Min(100, (int)Math.Round(_currentPct)));
            using (Font stageFont = new Font("Segoe UI", 13f, FontStyle.Regular, GraphicsUnit.Pixel))
            using (SolidBrush stageBrush = new SolidBrush(Color.FromArgb(226, 232, 240)))
            {
                RectangleF stageRect = new RectangleF(38f, 184f, 355f, 22f);
                using (StringFormat sfLeft = new StringFormat() { Trimming = StringTrimming.EllipsisCharacter, FormatFlags = StringFormatFlags.NoWrap })
                {
                    g.DrawString(_stageText, stageFont, stageBrush, stageRect, sfLeft);
                }
            }

            using (Font pctFont = new Font("Segoe UI", 13f, FontStyle.Bold, GraphicsUnit.Pixel))
            using (SolidBrush pctBrush = new SolidBrush(Color.FromArgb(167, 139, 250)))
            using (StringFormat sfRight = new StringFormat() { Alignment = StringAlignment.Far })
            {
                g.DrawString(pctInt.ToString() + "%", pctFont, pctBrush, new RectangleF(385f, 184f, 67f, 22f), sfRight);
            }

            // Полоса прогресса с градиентом и бегущим бликом
            Rectangle trackRect = new Rectangle(38, 214, baseW - 76, 8);
            using (GraphicsPath trackPath = CreateRoundedRect(trackRect, 4))
            using (SolidBrush trackBrush = new SolidBrush(Color.FromArgb(24, 27, 42)))
            {
                g.FillPath(trackBrush, trackPath);
            }

            int fillW = Math.Max(14, (int)Math.Round((baseW - 76) * (pctInt / 100.0)));
            Rectangle fillRect = new Rectangle(38, 214, fillW, 8);
            using (GraphicsPath fillPath = CreateRoundedRect(fillRect, 4))
            using (LinearGradientBrush fillBrush = new LinearGradientBrush(
                trackRect,
                Color.FromArgb(124, 58, 237),
                Color.FromArgb(56, 189, 248),
                0f
            ))
            {
                g.FillPath(fillBrush, fillPath);

                // Бегущий блик
                int shimX = trackRect.X + (int)(trackRect.Width * _shimmerPos);
                Rectangle shimRect = new Rectangle(shimX, trackRect.Y, 64, trackRect.Height);
                g.SetClip(fillPath);
                using (LinearGradientBrush shimBrush = new LinearGradientBrush(
                    shimRect,
                    Color.FromArgb(0, 255, 255, 255),
                    Color.FromArgb(95, 255, 255, 255),
                    0f
                ))
                {
                    g.FillRectangle(shimBrush, shimRect);
                }
                g.ResetClip();
            }
        }

        protected override void Dispose(bool disposing)
        {
            if (disposing)
            {
                if (_animTimer != null)
                {
                    _animTimer.Stop();
                    _animTimer.Dispose();
                }
                if (_logoImage != null)
                {
                    _logoImage.Dispose();
                }
            }
            base.Dispose(disposing);
        }
    }

    static class Program
    {
        [DllImport("shell32.dll", SetLastError = true)]
        static extern void SetCurrentProcessExplicitAppUserModelID([MarshalAs(UnmanagedType.LPWStr)] string AppID);

        [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
        static extern bool SetDllDirectory(string lpPathName);

        [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
        static extern IntPtr LoadLibrary(string lpFileName);

        [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Ansi)]
        static extern IntPtr GetProcAddress(IntPtr hModule, string procName);

        [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
        static extern IntPtr OpenMutex(uint dwDesiredAccess, bool bInheritHandle, string lpName);

        [DllImport("kernel32.dll", SetLastError = true)]
        static extern bool CloseHandle(IntPtr hObject);

        [DllImport("user32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
        static extern IntPtr FindWindowW(string lpClassName, string lpWindowName);

        [DllImport("user32.dll")]
        static extern bool IsIconic(IntPtr hWnd);

        [DllImport("user32.dll")]
        static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);

        [DllImport("user32.dll")]
        static extern bool SetForegroundWindow(IntPtr hWnd);

        [UnmanagedFunctionPointer(CallingConvention.Cdecl)]
        private delegate int PyMainDelegate(
            int argc,
            [MarshalAs(UnmanagedType.LPArray, ArraySubType = UnmanagedType.LPWStr)] string[] argv
        );

        private static bool TryActivateExistingInstance()
        {
            IntPtr hMutex = IntPtr.Zero;
            try
            {
                hMutex = OpenMutex(0x00100000u, false, "Global\\AI_PC_Assistant_App_Instance_Mutex");
                if (hMutex == IntPtr.Zero) return false;

                string[] titles = new string[]
                {
                    "NoiraLimai — Помощница для ПК v2.1",
                    "NoiraLimai — Помощница для ПК v2.0",
                    "NoiraLimai — Помощник для ПК v2.0",
                    "NoiraLimai — Помощница для ПК v1.6",
                    "AI PC Assistant - Помощник для ПК"
                };
                foreach (string title in titles)
                {
                    IntPtr hwnd = FindWindowW(null, title);
                    if (hwnd != IntPtr.Zero)
                    {
                        if (IsIconic(hwnd))
                            ShowWindow(hwnd, 9);
                        else
                            ShowWindow(hwnd, 5);
                        SetForegroundWindow(hwnd);
                        return true;
                    }
                }
            }
            catch { }
            finally
            {
                if (hMutex != IntPtr.Zero)
                {
                    try { CloseHandle(hMutex); } catch { }
                }
            }
            return false;
        }

        private static string FindPythonExecutable(string assistantDir, string rootDir)
        {
            List<string> candidates = new List<string>();

            // 1. Локальное виртуальное окружение (создаётся инсталлятором)
            candidates.Add(Path.Combine(rootDir, ".venv", "Scripts", "pythonw.exe"));
            candidates.Add(Path.Combine(rootDir, ".venv", "Scripts", "python.exe"));
            candidates.Add(Path.Combine(assistantDir, ".venv", "Scripts", "pythonw.exe"));
            candidates.Add(Path.Combine(assistantDir, ".venv", "Scripts", "python.exe"));

            // 2. Реестр Windows (приоритет 3.14 -> 3.13 -> 3.12 -> 3.11 -> 3.15)
            string[] preferredVersions = new string[] { "3.14", "3.13", "3.12", "3.11", "3.15" };
            foreach (string ver in preferredVersions)
            {
                AddFromRegistry(Registry.CurrentUser, @"SOFTWARE\Python\PythonCore\" + ver + @"\InstallPath", candidates);
                AddFromRegistry(Registry.LocalMachine, @"SOFTWARE\Python\PythonCore\" + ver + @"\InstallPath", candidates);
            }

            // 3. Python Install Manager (%LOCALAPPDATA%\Python\pythoncore-*)
            string localAppData = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            string pyMgrDir = Path.Combine(localAppData, "Python");
            if (Directory.Exists(pyMgrDir))
            {
                foreach (string ver in new string[] { "3.14", "3.13", "3.12", "3.11", "3.15" })
                {
                    try
                    {
                        foreach (string dir in Directory.GetDirectories(pyMgrDir, "pythoncore-" + ver + "*"))
                        {
                            candidates.Add(Path.Combine(dir, "pythonw.exe"));
                            candidates.Add(Path.Combine(dir, "python.exe"));
                        }
                    }
                    catch { }
                }
            }

            // 4. Классические папки установки Python
            string userPrograms = Path.Combine(localAppData, "Programs", "Python");
            foreach (string verTag in new string[] { "Python314", "Python313", "Python312", "Python311", "Python315" })
            {
                candidates.Add(Path.Combine(@"C:\" + verTag, "pythonw.exe"));
                candidates.Add(Path.Combine(@"C:\" + verTag, "python.exe"));
                candidates.Add(Path.Combine(userPrograms, verTag, "pythonw.exe"));
                candidates.Add(Path.Combine(userPrograms, verTag, "python.exe"));
                candidates.Add(Path.Combine(@"C:\Program Files\" + verTag, "pythonw.exe"));
                candidates.Add(Path.Combine(@"C:\Program Files\" + verTag, "python.exe"));
            }

            // 5. PATH
            string pathEnv = Environment.GetEnvironmentVariable("PATH") ?? "";
            foreach (string dir in pathEnv.Split(';'))
            {
                string trimmed = dir.Trim();
                if (trimmed.Length == 0) continue;
                if (trimmed.IndexOf("WindowsApps", StringComparison.OrdinalIgnoreCase) >= 0) continue;
                candidates.Add(Path.Combine(trimmed, "pythonw.exe"));
                candidates.Add(Path.Combine(trimmed, "python.exe"));
            }

            foreach (string cand in candidates)
            {
                try
                {
                    if (!string.IsNullOrEmpty(cand) && File.Exists(cand))
                    {
                        return Path.GetFullPath(cand);
                    }
                }
                catch { }
            }

            // 6. Последний шанс: py.exe launcher
            string winDir = Environment.GetFolderPath(Environment.SpecialFolder.Windows);
            string pyLauncher = Path.Combine(winDir, "py.exe");
            if (File.Exists(pyLauncher)) return pyLauncher;

            return null;
        }

        private static void AddFromRegistry(RegistryKey root, string subKey, List<string> target)
        {
            try
            {
                using (RegistryKey rk = root.OpenSubKey(subKey))
                {
                    if (rk == null) return;
                    string winExe = rk.GetValue("WindowedExecutablePath") as string;
                    string exe = rk.GetValue("ExecutablePath") as string;
                    string folder = rk.GetValue(null) as string;
                    if (!string.IsNullOrEmpty(winExe)) target.Add(winExe);
                    if (!string.IsNullOrEmpty(exe)) target.Add(exe);
                    if (!string.IsNullOrEmpty(folder))
                    {
                        target.Add(Path.Combine(folder, "pythonw.exe"));
                        target.Add(Path.Combine(folder, "python.exe"));
                    }
                }
            }
            catch { }
        }

        private static bool ResolvePythonHomeAndDll(string pythonExe, out string pyHome, out string pyDll)
        {
            pyHome = null;
            pyDll = null;
            if (string.IsNullOrEmpty(pythonExe) || !File.Exists(pythonExe)) return false;
            if (string.Equals(Path.GetFileName(pythonExe), "py.exe", StringComparison.OrdinalIgnoreCase)) return false;

            try
            {
                string exeDir = Path.GetDirectoryName(Path.GetFullPath(pythonExe));
                string parentDir = Path.GetDirectoryName(exeDir);
                string[] cfgCandidates = new string[]
                {
                    Path.Combine(exeDir, "pyvenv.cfg"),
                    string.IsNullOrEmpty(parentDir) ? "" : Path.Combine(parentDir, "pyvenv.cfg"),
                };
                foreach (string cfg in cfgCandidates)
                {
                    if (string.IsNullOrEmpty(cfg) || !File.Exists(cfg)) continue;
                    foreach (string line in File.ReadAllLines(cfg, Encoding.UTF8))
                    {
                        Match m = Regex.Match(line, @"^\s*home\s*=\s*(.+?)\s*$", RegexOptions.IgnoreCase);
                        if (m.Success)
                        {
                            string homeVal = m.Groups[1].Value.Trim().Trim('"');
                            if (Directory.Exists(homeVal))
                            {
                                pyHome = Path.GetFullPath(homeVal);
                                break;
                            }
                        }
                    }
                    if (!string.IsNullOrEmpty(pyHome)) break;
                }

                if (string.IsNullOrEmpty(pyHome))
                {
                    pyHome = exeDir;
                }

                string[] dlls = Directory.GetFiles(pyHome, "python3*.dll");
                Array.Sort(dlls, StringComparer.OrdinalIgnoreCase);
                foreach (string d in dlls)
                {
                    string name = Path.GetFileName(d);
                    if (Regex.IsMatch(name, @"^python3\d+\.dll$", RegexOptions.IgnoreCase))
                    {
                        pyDll = d;
                        return true;
                    }
                }
            }
            catch { }
            return false;
        }

        private static bool TryRunPythonInProcess(string pythonExe, string assistantDir, string scriptToRun, List<string> forwardArgs, out int exitCode)
        {
            exitCode = 1;
            string pyHome, pyDll;
            if (!ResolvePythonHomeAndDll(pythonExe, out pyHome, out pyDll))
            {
                return false;
            }

            try
            {
                string venvScripts = Path.GetDirectoryName(pythonExe) ?? "";
                string curPath = Environment.GetEnvironmentVariable("PATH") ?? "";
                List<string> pathAdditions = new List<string>();
                if (!string.IsNullOrEmpty(venvScripts) && curPath.IndexOf(venvScripts, StringComparison.OrdinalIgnoreCase) < 0)
                    pathAdditions.Add(venvScripts);
                if (!string.IsNullOrEmpty(pyHome) && curPath.IndexOf(pyHome, StringComparison.OrdinalIgnoreCase) < 0)
                    pathAdditions.Add(pyHome);
                if (!string.IsNullOrEmpty(assistantDir) && curPath.IndexOf(assistantDir, StringComparison.OrdinalIgnoreCase) < 0)
                    pathAdditions.Add(assistantDir);
                if (pathAdditions.Count > 0)
                    Environment.SetEnvironmentVariable("PATH", string.Join(";", pathAdditions) + ";" + curPath);

                SetDllDirectory(pyHome);
                IntPtr hMod = LoadLibrary(pyDll);
                if (hMod == IntPtr.Zero) return false;

                IntPtr pPyMain = GetProcAddress(hMod, "Py_Main");
                if (pPyMain == IntPtr.Zero) return false;

                PyMainDelegate pyMain = (PyMainDelegate)Marshal.GetDelegateForFunctionPointer(pPyMain, typeof(PyMainDelegate));
                List<string> pyArgs = new List<string>();
                // Передаем путь к .venv/pythonw.exe в argv[0], чтобы CPython корректно активировал pyvenv.cfg,
                // оставляя образ процесса ОС как NoiraLimai.exe (с названием и иконкой NoiraLimai в Диспетчере задач).
                pyArgs.Add(pythonExe);
                pyArgs.Add(scriptToRun);
                if (forwardArgs != null)
                {
                    pyArgs.AddRange(forwardArgs);
                }

                exitCode = pyMain(pyArgs.Count, pyArgs.ToArray());
                return true;
            }
            catch
            {
                return false;
            }
        }

        private static string QuoteArg(string arg)
        {
            if (string.IsNullOrEmpty(arg)) return "\"\"";
            if (arg.IndexOfAny(new char[] { ' ', '\t', '"' }) < 0) return arg;
            return "\"" + arg.Replace("\"", "\\\"") + "\"";
        }

        [MTAThread]
        static int Main(string[] args)
        {
            EventWaitHandle splashCloseEvt = null;
            string statusFile = null;
            Process splashProc = null;
            bool isWorkerMode = false;
            bool isSilentFlag = false;

            try
            {
                try { SetCurrentProcessExplicitAppUserModelID("NoiraLimai.PC.Assistant.2.1"); } catch { }

                string exeDir = AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\', '/');
                string assistantDir = exeDir;
                string rootDir = Path.GetDirectoryName(assistantDir) ?? assistantDir;

                if (!File.Exists(Path.Combine(assistantDir, "app.py")))
                {
                    string subAssistant = Path.Combine(exeDir, "Assistant");
                    if (File.Exists(Path.Combine(subAssistant, "app.py")))
                    {
                        assistantDir = subAssistant;
                        rootDir = exeDir;
                    }
                }

                // Режим отдельного лёгкого процесса-заставки (--noira-splash <evtName> <statusFile> <parentPid>)
                // чтобы WinForms / STA не конфликтовал с потоком Qt6 / PySide6 основного процесса.
                if (args != null && args.Length >= 4 && string.Equals(args[0], "--noira-splash", StringComparison.OrdinalIgnoreCase))
                {
                    return RunSplashWindowProcess(assistantDir, rootDir, args[1], args[2], args[3]);
                }

                string appScript = Path.Combine(assistantDir, "app.py");
                string scriptToRun = appScript;
                string customPythonOverride = null;
                List<string> forwardArgs = new List<string>();

                if (args != null)
                {
                    for (int i = 0; i < args.Length; i++)
                    {
                        string a = args[i];
                        if (string.Equals(a, "--noira-worker", StringComparison.OrdinalIgnoreCase))
                        {
                            isWorkerMode = true;
                            if (i + 1 < args.Length)
                            {
                                scriptToRun = Path.GetFullPath(args[++i]);
                            }
                            continue;
                        }
                        if (string.Equals(a, "--noira-python", StringComparison.OrdinalIgnoreCase))
                        {
                            if (i + 1 < args.Length)
                            {
                                customPythonOverride = Path.GetFullPath(args[++i]);
                            }
                            continue;
                        }
                        if (!isWorkerMode && scriptToRun == appScript && a.EndsWith(".py", StringComparison.OrdinalIgnoreCase) && File.Exists(a))
                        {
                            scriptToRun = Path.GetFullPath(a);
                            continue;
                        }
                        string low = a.ToLowerInvariant();
                        if (low == "--hidden" || low == "--minimized" || low.Contains("telegram_userbot"))
                        {
                            isSilentFlag = true;
                        }
                        forwardArgs.Add(a);
                    }
                }

                if (!File.Exists(scriptToRun))
                {
                    if (!isWorkerMode)
                    {
                        MessageBox.Show(
                            "Не найден файл Assistant\\app.py.\nПроверьте целостность папки NoiraLimai или запустите NoiraLimai_Setup.exe.",
                            "NoiraLimai — Ошибка запуска",
                            MessageBoxButtons.OK,
                            MessageBoxIcon.Error
                        );
                    }
                    return 1;
                }

                if (!isWorkerMode && !isSilentFlag && TryActivateExistingInstance())
                {
                    return 0;
                }

                // Подключаем локальный FFmpeg, если он распакован рядом с проектом
                string[] ffmpegDirs = new string[] {
                    Path.Combine(rootDir, "tools", "ffmpeg"),
                    Path.Combine(assistantDir, "tools", "ffmpeg")
                };
                string curPath = Environment.GetEnvironmentVariable("PATH") ?? "";
                foreach (string fd in ffmpegDirs)
                {
                    if (Directory.Exists(fd) && curPath.IndexOf(fd, StringComparison.OrdinalIgnoreCase) < 0)
                    {
                        curPath = fd + ";" + curPath;
                    }
                }
                Environment.SetEnvironmentVariable("PATH", curPath);

                string pythonExe = !string.IsNullOrEmpty(customPythonOverride) && File.Exists(customPythonOverride)
                    ? customPythonOverride
                    : FindPythonExecutable(assistantDir, rootDir);
                if (string.IsNullOrEmpty(pythonExe))
                {
                    string setupExe = Path.Combine(rootDir, "NoiraLimai_Setup.exe");
                    if (!File.Exists(setupExe)) setupExe = Path.Combine(assistantDir, "NoiraLimai_Setup.exe");
                    if (!isWorkerMode && File.Exists(setupExe))
                    {
                        DialogResult dr = MessageBox.Show(
                            "На компьютере не найдено настроенное окружение Python для NoiraLimai.\n\nЗапустить установщик NoiraLimai_Setup.exe?",
                            "NoiraLimai — Требуется установка компонентов",
                            MessageBoxButtons.YesNo,
                            MessageBoxIcon.Question
                        );
                        if (dr == DialogResult.Yes)
                        {
                            Process.Start(new ProcessStartInfo(setupExe) { UseShellExecute = true, WorkingDirectory = Path.GetDirectoryName(setupExe) });
                        }
                        return 1;
                    }

                    if (!isWorkerMode)
                    {
                        MessageBox.Show(
                            "Не найден установленный Python (3.11–3.15) или окружение .venv.\nЗапустите NoiraLimai_Setup.exe для автоматической настройки.",
                            "NoiraLimai — Ошибка запуска",
                            MessageBoxButtons.OK,
                            MessageBoxIcon.Error
                        );
                    }
                    return 1;
                }

                // Запускаем окно загрузки до тяжёлого импорта Python и PySide6 в изолированном дочернем процессе
                if (!isWorkerMode && !isSilentFlag)
                {
                    int curPid = Process.GetCurrentProcess().Id;
                    string pidTag = curPid.ToString();
                    string evtName = "Local\\NoiraLimai_SplashReady_" + pidTag;
                    statusFile = Path.Combine(Path.GetTempPath(), "noira_splash_" + pidTag + ".txt");
                    try { File.WriteAllText(statusFile, "8|Запуск среды NoiraLimai...", new UTF8Encoding(false)); } catch { }
                    splashCloseEvt = new EventWaitHandle(false, EventResetMode.ManualReset, evtName);
                    Environment.SetEnvironmentVariable("NOIRA_SPLASH_EVENT", evtName);
                    Environment.SetEnvironmentVariable("NOIRA_SPLASH_STATUS_FILE", statusFile);

                    try
                    {
                        string selfExe = Process.GetCurrentProcess().MainModule.FileName;
                        ProcessStartInfo splashPsi = new ProcessStartInfo();
                        splashPsi.FileName = selfExe;
                        splashPsi.Arguments = "--noira-splash " + QuoteArg(evtName) + " " + QuoteArg(statusFile) + " " + pidTag;
                        splashPsi.WorkingDirectory = assistantDir;
                        splashPsi.UseShellExecute = false;
                        splashPsi.CreateNoWindow = true;
                        splashProc = Process.Start(splashPsi);
                    }
                    catch { splashProc = null; }
                }

                if (!isWorkerMode)
                {
                    try { Directory.SetCurrentDirectory(assistantDir); } catch { }
                }
                else
                {
                    string scriptDir = Path.GetDirectoryName(scriptToRun);
                    if (!string.IsNullOrEmpty(scriptDir) && Directory.Exists(scriptDir))
                    {
                        try { Directory.SetCurrentDirectory(scriptDir); } catch { }
                    }
                }

                int inProcCode;
                if (TryRunPythonInProcess(pythonExe, assistantDir, scriptToRun, forwardArgs, out inProcCode))
                {
                    bool windowWasShown = false;
                    try { windowWasShown = (splashCloseEvt != null && splashCloseEvt.WaitOne(0)); } catch { }
                    try { if (splashCloseEvt != null) splashCloseEvt.Set(); } catch { }
                    if (!isWorkerMode && inProcCode != 0 && !windowWasShown)
                    {
                        ShowCrashDiagnostic(rootDir, inProcCode);
                    }
                    return inProcCode;
                }

                // Резервный внешний запуск pythonw.exe, если CPython DLL не удалось загрузить в процесс
                StringBuilder argBuilder = new StringBuilder();
                argBuilder.Append(QuoteArg(scriptToRun));
                foreach (string fa in forwardArgs)
                {
                    argBuilder.Append(" ");
                    argBuilder.Append(QuoteArg(fa));
                }

                ProcessStartInfo psi = new ProcessStartInfo();
                psi.FileName = pythonExe;
                psi.Arguments = argBuilder.ToString();
                psi.WorkingDirectory = isWorkerMode ? (Path.GetDirectoryName(scriptToRun) ?? assistantDir) : assistantDir;
                psi.UseShellExecute = false;
                psi.CreateNoWindow = true;

                Process proc = Process.Start(psi);
                if (proc == null)
                {
                    try { if (splashCloseEvt != null) splashCloseEvt.Set(); } catch { }
                    if (!isWorkerMode)
                    {
                        MessageBox.Show("Не удалось запустить процесс Python.", "NoiraLimai — Ошибка запуска", MessageBoxButtons.OK, MessageBoxIcon.Error);
                    }
                    return 1;
                }

                if (!isWorkerMode && splashProc != null)
                {
                    // Дожидаемся сигнала от app.py о появлении MainWindow или выхода процесса
                    while (!proc.HasExited)
                    {
                        if (splashCloseEvt != null && splashCloseEvt.WaitOne(150))
                        {
                            break;
                        }
                    }
                    try { if (splashCloseEvt != null) splashCloseEvt.Set(); } catch { }
                }

                if (!isWorkerMode && proc.WaitForExit(1500) && proc.ExitCode != 0)
                {
                    ShowCrashDiagnostic(rootDir, proc.ExitCode);
                    return proc.ExitCode;
                }

                return 0;
            }
            catch (Exception ex)
            {
                try { if (splashCloseEvt != null) splashCloseEvt.Set(); } catch { }
                if (!isWorkerMode)
                {
                    MessageBox.Show(
                        "Ошибка запуска NoiraLimai:\n\n" + ex.Message,
                        "NoiraLimai — Ошибка запуска",
                        MessageBoxButtons.OK,
                        MessageBoxIcon.Error
                    );
                }
                return 1;
            }
            finally
            {
                try { if (splashCloseEvt != null) splashCloseEvt.Set(); } catch { }
                if (splashProc != null)
                {
                    try
                    {
                        if (!splashProc.HasExited && !splashProc.WaitForExit(1200))
                        {
                            splashProc.Kill();
                        }
                    }
                    catch { }
                    try { splashProc.Dispose(); } catch { }
                }
                if (splashCloseEvt != null)
                {
                    try { splashCloseEvt.Dispose(); } catch { }
                }
                if (!string.IsNullOrEmpty(statusFile))
                {
                    try { if (File.Exists(statusFile)) File.Delete(statusFile); } catch { }
                }
            }
        }

        private static int RunSplashWindowProcess(string assistantDir, string rootDir, string evtName, string statusFile, string parentPidStr)
        {
            EventWaitHandle evt = null;
            Process parentProc = null;
            try
            {
                int parentPid;
                if (int.TryParse(parentPidStr, out parentPid) && parentPid > 0)
                {
                    try { parentProc = Process.GetProcessById(parentPid); } catch { parentProc = null; }
                }
                try { evt = EventWaitHandle.OpenExisting(evtName); } catch { evt = null; }

                int exitCode = 0;
                Thread sta = new Thread(() =>
                {
                    try
                    {
                        Application.EnableVisualStyles();
                        Application.SetCompatibleTextRenderingDefault(false);
                        NoiraSplashForm form = new NoiraSplashForm(assistantDir, rootDir, statusFile, evt, parentProc);
                        Application.Run(form);
                    }
                    catch
                    {
                        exitCode = 1;
                    }
                });
                sta.SetApartmentState(ApartmentState.STA);
                sta.Start();
                sta.Join();
                return exitCode;
            }
            finally
            {
                try { if (evt != null) evt.Dispose(); } catch { }
                try { if (parentProc != null) parentProc.Dispose(); } catch { }
            }
        }

        private static void ShowCrashDiagnostic(string rootDir, int exitCode)
        {
            string setupExe = Path.Combine(rootDir, "NoiraLimai_Setup.exe");
            if (File.Exists(setupExe))
            {
                DialogResult dr = MessageBox.Show(
                    "Приложение завершилось с ошибкой при старте (код " + exitCode + ").\nВозможно, не установлены библиотеки или Visual C++.\n\nЗапустить мастер диагностики и установки NoiraLimai_Setup.exe?",
                    "NoiraLimai — Диагностика запуска",
                    MessageBoxButtons.YesNo,
                    MessageBoxIcon.Warning
                );
                if (dr == DialogResult.Yes)
                {
                    Process.Start(new ProcessStartInfo(setupExe) { UseShellExecute = true, WorkingDirectory = rootDir });
                }
            }
            else
            {
                MessageBox.Show(
                    "Приложение завершилось с ошибкой (код " + exitCode + "). Проверьте Assistant\\assistant_startup.log.",
                    "NoiraLimai — Ошибка запуска",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error
                );
            }
        }
    }
}
