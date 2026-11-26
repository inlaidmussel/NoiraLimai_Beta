using System;
using System.IO;
using System.Text;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Reflection;
using System.Windows.Forms;

[assembly: AssemblyTitle("NoiraLimai — Помощница для ПК")]
[assembly: AssemblyDescription("Персональная умная ИИ-помощница NoiraLimai")]
[assembly: AssemblyConfiguration("")]
[assembly: AssemblyCompany("NoiraLimai")]
[assembly: AssemblyProduct("NoiraLimai PC Assistant")]
[assembly: AssemblyCopyright("Copyright © 2026 NoiraLimai")]
[assembly: AssemblyTrademark("NoiraLimai")]
[assembly: AssemblyCulture("")]
[assembly: AssemblyFileVersion("2.0.0.0")]
[assembly: AssemblyVersion("2.0.0.0")]

namespace NoiraLimai
{
    static class Program
    {
        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        static extern bool SetDllDirectory(string lpPathName);

        [DllImport("shell32.dll", SetLastError = true)]
        static extern void SetCurrentProcessExplicitAppUserModelID([MarshalAs(UnmanagedType.LPWStr)] string AppID);

        [DllImport("python315.dll", CallingConvention = CallingConvention.Cdecl)]
        static extern void Py_Initialize();

        [DllImport("python315.dll", CallingConvention = CallingConvention.Cdecl, CharSet = CharSet.Ansi)]
        static extern int PyRun_SimpleString(string code);

        [DllImport("python315.dll", CallingConvention = CallingConvention.Cdecl)]
        static extern void Py_Finalize();

        [STAThread]
        static int Main(string[] args)
        {
            try
            {
                // 1. Set Windows Application User Model ID for Taskbar and Task Manager
                try
                {
                    SetCurrentProcessExplicitAppUserModelID("NoiraLimai.PC.Assistant.2.0");
                }
                catch { }

                // 2. Configure Python 3.15 DLL Directory and PATH
                string pythonDir = @"C:\Python315";
                if (!Directory.Exists(pythonDir))
                {
                    // Fallback search
                    string[] candidates = new string[] {
                        @"C:\Program Files\Python315",
                        @"C:\Users\" + Environment.UserName + @"\AppData\Local\Programs\Python\Python315"
                    };
                    foreach (var c in candidates)
                    {
                        if (Directory.Exists(c)) { pythonDir = c; break; }
                    }
                }

                SetDllDirectory(pythonDir);

                string currentPath = Environment.GetEnvironmentVariable("PATH") ?? "";
                if (!currentPath.Contains(pythonDir))
                {
                    Environment.SetEnvironmentVariable("PATH", pythonDir + ";" + Path.Combine(pythonDir, "Scripts") + ";" + currentPath);
                }

                // Base Assistant directory (dynamic and portable)
                string assistantDir = AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\', '/');
                if (!File.Exists(Path.Combine(assistantDir, "app.py")))
                {
                    string subAssistant = Path.Combine(assistantDir, "Assistant");
                    if (File.Exists(Path.Combine(subAssistant, "app.py")))
                    {
                        assistantDir = subAssistant;
                    }
                }

                Directory.SetCurrentDirectory(assistantDir);

                // 3. Build Python startup script passing all command-line arguments
                StringBuilder sb = new StringBuilder();
                sb.AppendLine("import sys, os");
                sb.AppendLine("base_dir = r'" + assistantDir + "'");
                sb.AppendLine("os.chdir(base_dir)");
                sb.AppendLine("if base_dir not in sys.path: sys.path.insert(0, base_dir)");

                // Forward sys.argv
                List<string> pyArgs = new List<string>();
                pyArgs.Add(Path.Combine(assistantDir, "NoiraLimai.exe"));
                string scriptToRun = null;
                if (args != null)
                {
                    foreach (var a in args)
                    {
                        pyArgs.Add(a.Replace("\\", "\\\\").Replace("'", "\\'"));
                        if (scriptToRun == null && a.EndsWith(".py", StringComparison.OrdinalIgnoreCase))
                        {
                            scriptToRun = a.Replace("\\", "\\\\").Replace("'", "\\'");
                        }
                    }
                }

                sb.Append("sys.argv = [");
                for (int i = 0; i < pyArgs.Count; i++)
                {
                    sb.Append("r'" + pyArgs[i] + "'");
                    if (i < pyArgs.Count - 1) sb.Append(", ");
                }
                sb.AppendLine("]");

                sb.AppendLine("try:");
                if (scriptToRun != null)
                {
                    sb.AppendLine("    import runpy");
                    sb.AppendLine("    runpy.run_path(r'" + scriptToRun + "', run_name='__main__')");
                }
                else
                {
                    sb.AppendLine("    import app");
                    sb.AppendLine("    app.main()");
                }
                sb.AppendLine("except SystemExit as se:");
                sb.AppendLine("    sys.exit(se.code if se.code is not None else 0)");
                sb.AppendLine("except Exception as e:");
                sb.AppendLine("    import traceback");
                sb.AppendLine("    with open(os.path.join(base_dir, 'assistant_startup.log'), 'a', encoding='utf-8') as f:");
                sb.AppendLine("        f.write('\\nCRITICAL ERROR IN LAUNCHER:\\n' + traceback.format_exc())");
                sb.AppendLine("    raise");

                string pythonCode = sb.ToString();

                // 4. Initialize and run embedded Python
                Py_Initialize();
                int exitCode = PyRun_SimpleString(pythonCode);
                try { Py_Finalize(); } catch { }

                return exitCode;
            }
            catch (Exception ex)
            {
                MessageBox.Show(
                    "Ошибка запуска NoiraLimai:\n\n" + ex.Message + "\n\n" + ex.StackTrace,
                    "NoiraLimai — Ошибка запуска",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error
                );
                return 1;
            }
        }
    }
}
