// .NET Framework x64. No elevation or registry edits. Offline setup uses local files only.
using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Net;
using System.Security.Cryptography;
using System.Text;
using System.Windows.Forms;

[assembly: System.Runtime.Versioning.TargetFramework(".NETFramework,Version=v4.7.2")]
[assembly: System.Reflection.AssemblyVersion("0.8.5.0")]
[assembly: System.Reflection.AssemblyFileVersion("0.8.5.0")]

internal sealed class SciSetup
{
    const string Url = "https://www.python.org/ftp/python/3.15.3/python-3.15.3-amd64.zip";
    const string Digest = "dbc2e800084e725942726e67cc8d9e65574b3c8287f3f09bb89429a8ac284307";
    const string RuntimeName = "python-3.15.3-amd64";
    readonly string sci, script, offline;
    readonly Action<int, string> report;
    internal string Error { get; private set; }

    internal SciSetup(string folder, string app, Action<int, string> progress, bool bundled = false)
    {
        sci = Path.GetFullPath(folder);
        offline = bundled ? Path.Combine(app, "offline") : null;
        string regular = Path.Combine(app, "launcher", "sci.py");
        script = File.Exists(regular) ? regular : Path.Combine(app, "sci.py");
        report = progress;
    }

    sealed class Failure : Exception
    {
        internal readonly int Code;
        internal Failure(int code, string message) : base(message) { Code = code; }
    }

    static bool Exists(string path, bool directory)
    {
        FileAttributes flags;
        try { flags = File.GetAttributes(path); }
        catch (FileNotFoundException) { return false; }
        catch (DirectoryNotFoundException) { return false; }
        if ((flags & FileAttributes.ReparsePoint) != 0 ||
            ((flags & FileAttributes.Directory) != 0) != directory)
            throw new Failure(4, "Неожиданный файл или ссылка. Проверьте путь " + path);
        return true;
    }

    static void EnsureFolder(string path)
    {
        if (!Exists(path, true)) Directory.CreateDirectory(path);
    }

    byte[] Download()
    {
        const int limit = 128 * 1024 * 1024;
        byte[] bytes;
        try
        {
            ServicePointManager.SecurityProtocol = (SecurityProtocolType)3072;
            var request = (HttpWebRequest)WebRequest.Create(Url);
            request.AllowAutoRedirect = false;
            request.Timeout = 300000;
            request.ReadWriteTimeout = 30000;
            using (var deadline = new System.Threading.Timer(_ => request.Abort(), null, 300000, -1))
            using (var response = (HttpWebResponse)request.GetResponse())
            using (var stream = response.GetResponseStream())
            using (var data = new MemoryStream())
            {
                long total = response.ContentLength;
                if (response.StatusCode != HttpStatusCode.OK || total > limit) throw new InvalidDataException();
                int n, last = -1;
                var buffer = new byte[65536];
                while ((n = stream.Read(buffer, 0, buffer.Length)) > 0)
                {
                    if (data.Length + n > limit) throw new InvalidDataException();
                    data.Write(buffer, 0, n);
                    int mb = (int)(data.Length / 1048576);
                    if (mb != last)
                    {
                        last = mb;
                        report(10 + (int)(27 * data.Length / (total > 0 ? total : limit)),
                               "Загрузка Python 3.15.3 с python.org · " + mb + " МиБ");
                    }
                }
                if (total >= 0 && data.Length != total) throw new InvalidDataException();
                bytes = data.ToArray();
            }
        }
        catch (Exception) { throw new Failure(6, "Не удалось получить Python с python.org. Проверьте подключение."); }
        return Verified(bytes);
    }

    static byte[] Verified(byte[] bytes)
    {
        using (var hash = SHA256.Create())
            if (BitConverter.ToString(hash.ComputeHash(bytes)).Replace("-", "").ToLowerInvariant() != Digest)
                throw new Failure(7, "Контрольная сумма архива Python не совпала. Архив отклонён.");
        return bytes;
    }

    byte[] EmbeddedPython()
    {
        string path = Path.Combine(offline, RuntimeName + ".zip");
        if (!Exists(path, false) || new FileInfo(path).Length > 128 * 1024 * 1024)
            throw new Failure(7, "В установщике отсутствует архив Python.");
        return Verified(File.ReadAllBytes(path));
    }

    static string ExtractionPath(string absolute)
    {
        if (absolute.Length < 240 || absolute.StartsWith(@"\\?\")) return absolute;
        return absolute.StartsWith(@"\\") ? @"\\?\UNC\" + absolute.Substring(2) : @"\\?\" + absolute;
    }

    internal static void Unpack(byte[] bytes, string destination)
    {
        // Never merge an archive into an existing installation. A partial
        // extraction stays outside the final name and is never executed.
        string parent = Path.GetDirectoryName(Path.GetFullPath(destination));
        string stage = Path.Combine(parent, Path.GetRandomFileName());
        using (var zip = new ZipArchive(new MemoryStream(bytes, false), ZipArchiveMode.Read))
        {
            if (zip.Entries.Count > 30000) throw new InvalidDataException();
            string prefix = stage + "\\";
            long available = 512L * 1024 * 1024;
            var names = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            foreach (var entry in zip.Entries)
            {
                string path = entry.FullName.Replace('/', '\\').TrimEnd('\\');
                if (!names.Add(path) || Path.IsPathRooted(path) || path.Contains(":") ||
                    !Path.GetFullPath(Path.Combine(stage, path)).StartsWith(prefix, StringComparison.OrdinalIgnoreCase))
                    throw new InvalidDataException();
                foreach (string part in path.Split('\\'))
                    if (part.Length == 0 || part.EndsWith(".") || part.EndsWith(" ") ||
                        part.IndexOfAny(Path.GetInvalidFileNameChars()) >= 0) throw new InvalidDataException();
                if (entry.Length > available) throw new InvalidDataException();
                available -= entry.Length;
            }
            if (!Exists(parent, true) || Exists(stage, true) || Exists(destination, true))
                throw new InvalidDataException();
            Directory.CreateDirectory(stage);
            foreach (var entry in zip.Entries)
            {
                string path = ExtractionPath(Path.Combine(stage, entry.FullName.Replace('/', '\\')));
                if (path.EndsWith("\\")) { Directory.CreateDirectory(path); continue; }
                Directory.CreateDirectory(Path.GetDirectoryName(path));
                using (var source = entry.Open())
                using (var file = new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                {
                    source.CopyTo(file);
                    if (file.Length != entry.Length) throw new InvalidDataException();
                }
            }
        }
        if (!Exists(Path.Combine(stage, "python.exe"), false)) throw new InvalidDataException();
        Directory.Move(stage, destination);
    }

    int? Run(string python, bool check)
    {
        if (!File.Exists(python)) return null;
        if (!File.Exists(script)) throw new Failure(3, "Не найден файл sci.py. Проверьте установку Ablate.");
        var start = new ProcessStartInfo(python, "-I -B -X utf8 \"" + script + "\" " +
                                         (check ? "--check" : "--setup"))
        {
            UseShellExecute = false, CreateNoWindow = true,
            WorkingDirectory = Path.GetDirectoryName(script),
            RedirectStandardOutput = true, RedirectStandardError = true,
            StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8
        };
        start.EnvironmentVariables["ABLATE_SCI_ROOT"] = sci;
        if (offline != null) start.EnvironmentVariables["ABLATE_OFFLINE_SETUP"] = "1";
        var errors = new StringBuilder();
        using (var child = new Process { StartInfo = start })
        {
            child.OutputDataReceived += (sender, e) =>
            {
                string line = e.Data;
                int split = line == null ? -1 : line.IndexOf(' ');
                int value;
                if (split > 0 && Int32.TryParse(line.Substring(0, split), out value) && value >= 0 && value <= 100)
                    report(value, line.Substring(split + 1));
            };
            child.ErrorDataReceived += (sender, e) =>
            {
                if (e.Data == null) return;
                errors.AppendLine(e.Data);
                if (errors.Length > 2400) errors.Remove(0, errors.Length - 2400);
            };
            try { child.Start(); }
            catch (Win32Exception) { return null; }
            child.BeginOutputReadLine();
            child.BeginErrorReadLine();
            child.WaitForExit();
            Error = child.ExitCode == 0 || errors.Length == 0 ? null : errors.ToString().Trim();
            return child.ExitCode;
        }
    }

    int? TryPython(string exe, bool check)
    {
        if (!SciEnvironment.Ready(exe, Path.GetDirectoryName(script))) return null;
        int? code = Run(exe, check);
        if (code == 103 || code == 106 || (!check && code == 76)) return null;
        return code;
    }

    internal int Execute(bool check, IEnumerable<string> installed = null)
    {
        Error = null;
        try
        {
            string runtimes = Path.Combine(sci, "runtimes");
            string runtime = Path.Combine(runtimes, RuntimeName);
            string basePython = Path.Combine(runtime, "python.exe");
            foreach (string exe in SciEnvironment.Environments(sci, "python.exe"))
            {
                int? code = TryPython(exe, check);
                if (code.HasValue) return code.Value;
            }
            foreach (string exe in SciEnvironment.Managed(sci, "python.exe"))
            {
                int? code = TryPython(exe, check);
                if (code.HasValue && code != 8 && code != 10) return code.Value;
            }
            if (check) return 12;
            if (!File.Exists(script)) throw new Failure(3, "Не найден файл sci.py. Проверьте установку Ablate.");
            // Some registered distributions ship Tk but cannot create a usable
            // venv. Keep trying local interpreters, then use the pinned runtime.
            foreach (string exe in installed ?? SciEnvironment.Installed("python.exe"))
            {
                int? code = TryPython(exe, false);
                if (code.HasValue && code != 8 && code != 10) return code.Value;
            }
            EnsureFolder(sci);
            EnsureFolder(runtimes);
            if (!Exists(runtime, true))
            {
                if (offline != null && !Exists(offline, true))
                    throw new Failure(7, "Не найдены локальные компоненты установщика.");
                report(10, offline == null ? "Загрузка Python 3.15.3 с python.org…" : "Проверка Python из установщика…");
                byte[] data = offline == null ? Download() : EmbeddedPython();
                report(40, "Проверка и распаковка Python…");
                try { Unpack(data, runtime); }
                catch (InvalidDataException) { throw new Failure(7, "Некорректный архив Python."); }
            }
            int? retry = Run(basePython, false);
            if (!retry.HasValue) throw new Failure(8, "Не удалось запустить Python из " + runtime);
            return retry.Value;
        }
        catch (Failure ex) { Error = ex.Message; return ex.Code; }
        catch (Exception ex)
        {
            Error = "Не удалось подготовить Sci. " + ex.Message;
            return ex is IOException || ex is UnauthorizedAccessException ? 11 : 13;
        }
    }

    [STAThread]
    static int Main(string[] args)
    {
        // Tcl/Tk and the license tree in the CPython archive can exceed MAX_PATH in a redirected profile.
        AppContext.SetSwitch("Switch.System.IO.UseLegacyPathHandling", false);
        AppContext.SetSwitch("Switch.System.IO.BlockLongPaths", false);
        string sci = Environment.GetEnvironmentVariable("ABLATE_SCI_ROOT");
        if (String.IsNullOrWhiteSpace(sci))
        {
            string local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            if (String.IsNullOrEmpty(local)) return 3;
            sci = Path.Combine(local, "Sci");
        }
        string root = AppDomain.CurrentDomain.BaseDirectory;
        bool bundled = Directory.Exists(Path.Combine(root, "offline"));
        if (args.Length != 0)
        {
            if (args.Length != 1 || (args[0] != "--check" && args[0] != "--silent" && args[0] != "--offline")) return 2;
            var setup = new SciSetup(sci, root, (n, text) => { }, bundled || args[0] == "--offline");
            int status = setup.Execute(args[0] == "--check");
            if (status != 0 && !String.IsNullOrEmpty(setup.Error))
            {
                using (var stream = new StreamWriter(Console.OpenStandardError(), new UTF8Encoding(false)))
                    stream.WriteLine(setup.Error);
            }
            return status;
        }
        Application.EnableVisualStyles();
        int result = 13;
        using (var form = new Form { Text = "Ablate · Подготовка Sci", ClientSize = new Size(480, 116),
                StartPosition = FormStartPosition.CenterScreen, FormBorderStyle = FormBorderStyle.FixedDialog,
                ControlBox = false, Font = SystemFonts.MessageBoxFont })
        using (var worker = new BackgroundWorker { WorkerReportsProgress = true })
        {
            var label = new Label { Left = 18, Top = 18, Width = 444, Height = 48 };
            var bar = new ProgressBar { Left = 18, Top = 75, Width = 444, Height = 17 };
            form.Controls.Add(label);
            form.Controls.Add(bar);
            var setup = new SciSetup(sci, root, (n, text) => worker.ReportProgress(n, text), bundled);
            worker.DoWork += (s, e) => { e.Result = setup.Execute(false); };
            worker.ProgressChanged += (s, e) =>
            {
                bar.Value = e.ProgressPercentage;
                label.Text = (string)e.UserState;
            };
            worker.RunWorkerCompleted += (s, e) =>
            {
                result = e.Error == null ? (int)e.Result : 13;
                if (result != 0)
                    MessageBox.Show(form, (setup.Error ?? "Ошибка подготовки Sci.") +
                        "\n\nПовторите запуск SciSetup.exe из папки Ablate. Код " + result + ".",
                        form.Text, MessageBoxButtons.OK, MessageBoxIcon.Error);
                form.Close();
            };
            form.Shown += (s, e) => worker.RunWorkerAsync();
            Application.Run(form);
        }
        return result;
    }
}
