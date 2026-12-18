using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using Microsoft.Win32;

// Bootstrap only. fast_start.py owns the Python/Tk compatibility check.
internal static class SciEnvironment
{
    static readonly string[] Versions = { "3.15", "3.14", "3.13", "3.12", "3.11" };

    static IEnumerable<string> Slots(string root)
    {
        foreach (string version in Versions)
            yield return Path.Combine(root, "env" + version.Replace(".", ""));
        yield return Path.Combine(root, "env");
        foreach (string version in Versions)
            yield return Path.Combine(root, @"apps\ablate\env" + version.Replace(".", ""));
    }

    static bool HasBase(string cfg, string executable)
    {
        try
        {
            // A venv redirector can outlive its base interpreter.
            foreach (string line in File.ReadLines(cfg))
            {
                int eq = line.IndexOf('=');
                if (eq <= 0 || !line.Substring(0, eq).Trim().Equals("home", StringComparison.OrdinalIgnoreCase))
                    continue;
                string home = line.Substring(eq + 1).Trim();
                return Path.IsPathRooted(home) && File.Exists(Path.Combine(home, executable));
            }
        }
        catch (IOException) { }
        catch (UnauthorizedAccessException) { }
        catch (ArgumentException) { }
        return false;
    }

    internal static IEnumerable<string> Environments(string root, string executable)
    {
        foreach (string dir in Slots(root))
        {
            string exe = Path.Combine(dir, "Scripts", executable);
            if (File.Exists(exe) && !File.Exists(Path.Combine(dir, ".ablate-pending")) &&
                HasBase(Path.Combine(dir, "pyvenv.cfg"), executable))
                yield return exe;
        }
    }

    static string RegistryFolder(RegistryKey hive, string version)
    {
        try
        {
            using (var key = hive.OpenSubKey(@"Software\Python\PythonCore\" + version + @"\InstallPath"))
            {
                if (key == null) return null;
                string folder = key.GetValue(null) as string;
                if (!String.IsNullOrWhiteSpace(folder)) return folder;
                string exe = key.GetValue("ExecutablePath") as string;
                if (!String.IsNullOrWhiteSpace(exe)) return Path.GetDirectoryName(exe);
            }
        }
        catch (IOException) { }
        catch (UnauthorizedAccessException) { }
        catch (System.Security.SecurityException) { }
        catch (ArgumentException) { }
        return null;
    }

    internal static IEnumerable<string> Installed(string executable)
    {
        // A caller specifying a private Sci root must never pick up the host Python.
        if (!String.IsNullOrWhiteSpace(Environment.GetEnvironmentVariable("ABLATE_SCI_ROOT"))) yield break;
        string local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        string programs = Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles);
        var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (string version in Versions)
        {
            string name = "Python" + version.Replace(".", "");
            foreach (string folder in new[] {
                RegistryFolder(Registry.CurrentUser, version), RegistryFolder(Registry.LocalMachine, version),
                Path.Combine(local, @"Programs\Python", name), Path.Combine(programs, name) })
            {
                // Only explicit local absolute paths. Never consult PATH or Store aliases.
                if (String.IsNullOrEmpty(folder) || folder.Length < 3 || folder[1] != ':' ||
                    (folder[2] != '\\' && folder[2] != '/') ||
                    folder.IndexOfAny(Path.GetInvalidPathChars()) >= 0 ||
                    folder.IndexOf(@"\WindowsApps", StringComparison.OrdinalIgnoreCase) >= 0) continue;
                string path = Path.Combine(folder, executable);
                if (seen.Add(path) && File.Exists(path)) yield return path;
            }
        }
    }

    internal static bool Ready(string python, string launcher)
    {
        if (!File.Exists(python)) return false;
        string script = Path.Combine(launcher, "fast_start.py");
        var start = new ProcessStartInfo(python, "-I -B -X utf8 \"" + script + "\" --check")
        {
            UseShellExecute = false, CreateNoWindow = true, WorkingDirectory = launcher
        };
        try
        {
            using (var check = Process.Start(start))
            {
                if (check == null) return false;
                if (check.WaitForExit(40000)) return check.ExitCode == 0;
                check.Kill();
            }
        }
        catch (Win32Exception) { }
        catch (InvalidOperationException) { }
        return false;
    }
}
