using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Windows.Forms;

[assembly: AssemblyTitle("Ablate")]
[assembly: AssemblyProduct("Ablate")]
[assembly: AssemblyDescription("Ablate · LA-ICP-MS")]
[assembly: AssemblyVersion("0.2.1.0")]
[assembly: AssemblyFileVersion("0.2.1.0")]

internal static class Launcher
{
    private static int Fail(string message)
    {
        if (Environment.GetCommandLineArgs().Length == 2 && Environment.GetCommandLineArgs()[1] == "--probe")
            return 75;
        MessageBox.Show(message, "Ablate", MessageBoxButtons.OK, MessageBoxIcon.Error);
        return 1;
    }

    [STAThread]
    private static int Main(string[] args)
    {
        try
        {
            string root = AppDomain.CurrentDomain.BaseDirectory;
            string sci = Environment.GetEnvironmentVariable("ABLATE_SCI_ROOT") ??
                Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Sci");
            string env = Path.Combine(sci, "env315");
            string setup = Path.Combine(root, "SciSetup.exe");
            string script = Path.Combine(root, "launcher", "sci.py");
            if (!File.Exists(script))
                return Fail("Рядом с Ablate.exe отсутствует файл приложения.\n\n" + script);
            if (args.Length > 1)
                return Fail("Откройте один проект или архив за раз.");

            string arguments = "-I -B \"" + script + "\"";
            bool probe = args.Length == 1 && args[0] == "--probe";
            if (probe)
                arguments += " --probe";
            else if (args.Length == 1)
            {
                // Resolve relative project names before changing the child's working directory.
                string project = Path.GetFullPath(args[0]);
                if (!File.Exists(project))
                    return Fail("Файл проекта не найден.\n\n" + project);
                arguments += " \"" + project + "\"";
            }

            // The installer prepares Sci for its original account. Another
            // Windows user may start the machine-wide installation later.
            if (!File.Exists(Path.Combine(env, "Scripts", "pythonw.exe")) && !probe && File.Exists(setup) &&
                File.Exists(Path.Combine(root, "launcher", "programdata.flag")))
            {
                using (Process prepare = Process.Start(new ProcessStartInfo(setup) {
                    WorkingDirectory = root, UseShellExecute = false
                }))
                {
                    if (prepare == null) return Fail("Не удалось запустить подготовку Sci.");
                    prepare.WaitForExit();
                    if (prepare.ExitCode != 0) return prepare.ExitCode;
                }
            }
            if (!File.Exists(Path.Combine(env, "Scripts", "pythonw.exe"))) env = Path.Combine(sci, "env");
            string python = Path.Combine(env, "Scripts", "pythonw.exe");
            if (!File.Exists(python))
                python = Path.Combine(sci, "runtimes", "python-3.15.3-amd64", "pythonw.exe");
            if (!File.Exists(python))
                return Fail("Не найден Python 3.15 из Sci.\n\n" + python +
                            "\n\nПовторите подготовку Sci для текущего пользователя.");

            var start = new ProcessStartInfo(python, arguments)
            {
                WorkingDirectory = root,
                UseShellExecute = false,
                CreateNoWindow = true
            };
            start.EnvironmentVariables["ABLATE_SCI_ROOT"] = sci;
            using (Process child = Process.Start(start))
            {
                if (child == null) return Fail("Не удалось запустить Python.");
                if (!probe) return 0;
                child.WaitForExit();
                return child.ExitCode;
            }
        }
        catch (Exception error)
        {
            return Fail("Не удалось запустить Ablate.\n\n" + error.Message);
        }
    }
}
