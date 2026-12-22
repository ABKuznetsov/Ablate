// Build with .NET Framework csc /target:winexe /platform:x64 and references
// System.Web.Extensions.dll and System.Windows.Forms.dll. Only the unelevated
// application imports wheel contents. This helper copies verified bytes.
using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Security.Principal;
using System.Text;
using System.Text.RegularExpressions;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Win32.SafeHandles;

internal static class CoreUpdater
{
    const int InvalidArgs = 2, BadPath = 3, BadLocal = 4, Busy = 5, Network = 6,
              Metadata = 7, BadWheel = 8, Disk = 9, Unexpected = 10, Cancelled = 11;
    const int JsonLimit = 4 * 1024 * 1024, WheelLimit = 8 * 1024 * 1024;
    const string VersionPattern = @"\A[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}(?:(?:a|b|rc)[0-9]{1,5}|\.post[0-9]{1,5})?\z";
    const string ComponentVersion = @"(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}";
    static readonly UTF8Encoding Utf8 = new UTF8Encoding(false, true);

    sealed class Failure : Exception
    {
        internal readonly int Code;
        internal Failure(int code) { Code = code; }
    }

    sealed class Release
    {
        internal readonly string Version, Hash, Filename;
        public override string ToString() { return Version + " " + Hash; }

        internal Release(string version, string hash, int error, string component = "core")
        {
            if (!Regex.IsMatch(version, component == "core" ? VersionPattern : @"\A" + ComponentVersion + @"\z") ||
                !Regex.IsMatch(hash, @"\A[0-9a-fA-F]{64}\z"))
                throw new Failure(error);
            Version = version;
            Hash = hash.ToLowerInvariant();
            Filename = PackageName(component) + "-" + version + "-py3-none-any.whl";
        }
    }

    static string Digest(byte[] bytes)
    {
        using (var sha = SHA256.Create())
            return BitConverter.ToString(sha.ComputeHash(bytes)).Replace("-", "").ToLowerInvariant();
    }

    static byte[] ReadLimited(Stream stream, int limit, int error)
    {
        using (var data = new MemoryStream())
        {
            var buffer = new byte[16384];
            int n;
            while ((n = stream.Read(buffer, 0, buffer.Length)) > 0)
            {
                if (data.Length + n > limit) throw new Failure(error);
                data.Write(buffer, 0, n);
            }
            return data.ToArray();
        }
    }

    static byte[] Download(Uri uri, int limit, int error)
    {
        try
        {
            ServicePointManager.SecurityProtocol = (SecurityProtocolType)3072; // TLS 1.2
            var request = (HttpWebRequest)WebRequest.Create(uri);
            request.AllowAutoRedirect = false;
            request.UseDefaultCredentials = false;
            request.Method = "GET";
            request.UserAgent = "Ablate-CoreUpdater/1";
            request.Timeout = request.ReadWriteTimeout = 20000;
            // ReadWriteTimeout alone would allow an arbitrarily slow trickle.
            using (var deadline = new System.Threading.Timer(_ => request.Abort(), null, 20000, -1))
            using (var response = (HttpWebResponse)request.GetResponse())
            {
                if (response.StatusCode != HttpStatusCode.OK) throw new Failure(Network);
                if (response.ContentLength > limit) throw new Failure(error);
                using (Stream stream = response.GetResponseStream())
                    return ReadLimited(stream, limit, error);
            }
        }
        catch (Failure) { throw; }
        catch (Exception) { throw new Failure(Network); }
    }

    static Uri VerifyMetadata(byte[] data, Release release, out int size)
    {
        try
        {
            if (data.Length > JsonLimit) throw new Failure(Metadata);
            // No type resolver, object binding or dynamic loading.
            var parser = new JavaScriptSerializer { MaxJsonLength = JsonLimit, RecursionLimit = 32 };
            var doc = (Dictionary<string, object>)parser.DeserializeObject(Utf8.GetString(data));
            var info = (Dictionary<string, object>)doc["info"];
            if ((string)info["name"] != "scientific-core" || (string)info["version"] != release.Version ||
                (bool)info["yanked"]) throw new Failure(Metadata);
            Uri result = null;
            size = 0;
            foreach (Dictionary<string, object> file in (object[])doc["urls"])
            {
                if ((string)file["filename"] != release.Filename) continue;
                var digests = (Dictionary<string, object>)file["digests"];
                string url = (string)file["url"];
                size = (int)file["size"];
                if (result != null || (string)file["packagetype"] != "bdist_wheel" || (bool)file["yanked"] ||
                    !String.Equals((string)digests["sha256"], release.Hash, StringComparison.OrdinalIgnoreCase) ||
                    size <= 0 || size > WheelLimit ||
                    !url.StartsWith("https://files.pythonhosted.org/", StringComparison.Ordinal) ||
                    !Uri.TryCreate(url, UriKind.Absolute, out result) || result.Host != "files.pythonhosted.org" ||
                    !result.IsDefaultPort || result.UserInfo != "" || result.Query != "" || result.Fragment != "" ||
                    !result.AbsolutePath.EndsWith("/" + release.Filename, StringComparison.Ordinal))
                    throw new Failure(Metadata);
            }
            if (result == null) throw new Failure(Metadata);
            return result;
        }
        catch (Exception) { throw new Failure(Metadata); }
    }

    static bool CheckPath(string path, bool directory, bool optional)
    {
        FileAttributes flags;
        try { flags = File.GetAttributes(path); }
        catch (FileNotFoundException)
        {
            if (optional) return false;
            throw new Failure(BadPath);
        }
        catch (DirectoryNotFoundException) { throw new Failure(BadPath); }
        if ((flags & FileAttributes.ReparsePoint) != 0 ||
            ((flags & FileAttributes.Directory) != 0) != directory) throw new Failure(BadPath);
        return true;
    }

    static void CheckDirectories(string path)
    {
        for (var dir = new DirectoryInfo(path); dir != null; dir = dir.Parent)
            CheckPath(dir.FullName, true, false);
    }

    static string CoreFolder(string root, string programFiles)
    {
        if (String.IsNullOrEmpty(programFiles)) throw new Failure(BadPath);
        root = Path.GetFullPath(root).TrimEnd('\\');
        string prefix = Path.GetFullPath(programFiles).TrimEnd('\\') + "\\";
        if (!root.StartsWith(prefix, StringComparison.OrdinalIgnoreCase)) throw new Failure(BadPath);
        CheckDirectories(root);
        string launcher = Path.Combine(root, "launcher");
        string folder = Path.Combine(root, "Scientific Core");
        CheckPath(launcher, true, false);
        CheckPath(Path.Combine(launcher, "programdata.flag"), false, false);
        CheckPath(folder, true, false);
        CheckPath(Path.Combine(folder, "core-bundled.txt"), false, false);
        return folder;
    }

    static bool IsPlugin(string component)
    {
        if (!component.StartsWith("plugin:", StringComparison.Ordinal)) return false;
        string id = component.Substring(7);
        return id.Length <= 48 && Regex.IsMatch(id, @"\A[a-z][a-z0-9]*(?:-[a-z0-9]+)*\z") &&
               !Regex.IsMatch(id, @"\A(?:aux|con|nul|prn|com[1-9]|lpt[1-9])\z");
    }

    static string PackageName(string component)
    {
        return component == "core" ? "scientific_core" : "ablate_" + component.Replace(':', '_').Replace('-', '_');
    }

    static List<string> PluginWheels(string path, string component)
    {
        var files = new List<string>();
        string pattern = @"\A" + Regex.Escape(PackageName(component)) + "-" + ComponentVersion + @"-py3-none-any\.whl\z";
        foreach (string file in Directory.EnumerateFiles(path))
            if (Regex.IsMatch(Path.GetFileName(file), pattern))
            {
                CheckPath(file, false, false);
                files.Add(file);
            }
        return files;
    }

    static int RemovePlugin(string path, string component)
    {
        if (!IsPlugin(component)) throw new Failure(InvalidArgs);
        string bundled = Path.Combine(path, "bundled.txt"), active = Path.Combine(path, "active.txt");
        Pointer(bundled, 1, component);
        var wheels = PluginWheels(path, component);
        if (CheckPath(active, false, true)) File.Delete(active);
        foreach (string wheel in wheels) File.Delete(wheel);
        File.Delete(bundled);
        if (Directory.GetFileSystemEntries(path).Length == 0) Directory.Delete(path);
        return 0;
    }

    // Called with the shared lock held. Publish a first install as a complete
    // directory so the loader never sees a plugin without its baseline wheel.
    static string ComponentFolder(string root, string component, Release next, byte[] wheel)
    {
        string path = Path.Combine(root, "Shell");
        if (component != "shell")
        {
            if (!IsPlugin(component)) throw new Failure(InvalidArgs);
            string plugins = Path.Combine(root, "Plugins");
            if (next != null && !CheckPath(plugins, true, true)) Directory.CreateDirectory(plugins);
            CheckPath(plugins, true, false);
            path = Path.Combine(plugins, component.Substring(7));
            bool fresh = !CheckPath(path, true, true);
            if (next != null && (fresh || !CheckPath(Path.Combine(path, "bundled.txt"), false, true)))
            {
                // Reinstallation alongside unrelated files is allowed only if
                // no managed wheel or pointer could be overwritten.
                if (!fresh && (CheckPath(Path.Combine(path, "active.txt"), false, true) ||
                               PluginWheels(path, component).Count > 0 ||
                               CheckPath(Path.Combine(path, next.Filename), false, true))) throw new Failure(BadLocal);
                string stage = fresh ? Path.Combine(plugins, ".new-" + Guid.NewGuid().ToString("N")) : path;
                if (fresh) Directory.CreateDirectory(stage);
                CheckPath(stage, true, false);
                bool wroteWheel = false, wrotePointer = false;
                try
                {
                    Publish(stage, next.Filename, wheel);
                    wroteWheel = true;
                    Publish(stage, "bundled.txt", Utf8.GetBytes(next + "\n"));
                    wrotePointer = true;
                    if (fresh) Directory.Move(stage, path);
                }
                catch
                {
                    if (wroteWheel) File.Delete(Path.Combine(stage, next.Filename));
                    if (wrotePointer) File.Delete(Path.Combine(stage, "bundled.txt"));
                    if (fresh) Directory.Delete(stage);
                    throw;
                }
                return null;
            }
        }
        CheckPath(path, true, false);
        CheckPath(Path.Combine(path, "bundled.txt"), false, false);
        return path;
    }

    [StructLayout(LayoutKind.Sequential)]
    struct FileInfoNative
    {
        internal uint attributes;
        internal System.Runtime.InteropServices.ComTypes.FILETIME created, accessed, written;
        internal uint volume, sizeHigh, sizeLow, links, indexHigh, indexLow;
    }

    [DllImport("kernel32.dll")]
    static extern bool GetFileInformationByHandle(SafeFileHandle file, out FileInfoNative info);

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)]
    static extern uint GetFinalPathNameByHandle(SafeFileHandle file, StringBuilder path, uint size, uint flags);

    static byte[] LocalWheel(string path, Release release)
    {
        if (!Regex.IsMatch(path, @"\A[A-Za-z]:\\") || path.Length >= 260 ||
            path.Substring(2).IndexOfAny(Path.GetInvalidPathChars()) >= 0 ||
            path.Substring(2).IndexOfAny(new[] { ':', '/', '*', '?' }) >= 0 ||
            Path.GetFileName(path) != release.Filename ||
            !String.Equals(Path.GetFullPath(path), path, StringComparison.OrdinalIgnoreCase))
            throw new Failure(BadPath);
        var type = new DriveInfo(path.Substring(0, 3)).DriveType;
        if (type != DriveType.Fixed && type != DriveType.Removable) throw new Failure(BadPath);
        CheckDirectories(Path.GetDirectoryName(path));
        CheckPath(path, false, false);
        using (var stream = File.OpenRead(path))
        {
            // Validate the opened object as well as the path. Do not follow
            // links introduced between directory inspection and opening it.
            FileInfoNative info;
            var actual = new StringBuilder(512);
            uint n = GetFinalPathNameByHandle(stream.SafeFileHandle, actual, (uint)actual.Capacity, 0);
            if (!GetFileInformationByHandle(stream.SafeFileHandle, out info) || info.links != 1 ||
                n == 0 || n >= actual.Capacity ||
                !String.Equals(actual.ToString(), @"\\?\" + path, StringComparison.OrdinalIgnoreCase))
                throw new Failure(BadPath);
            if (stream.Length == 0 || stream.Length > WheelLimit) throw new Failure(BadWheel);
            byte[] data = ReadLimited(stream, WheelLimit, BadWheel);
            if (Digest(data) != release.Hash) throw new Failure(BadWheel);
            return data;
        }
    }

    static FileStream Lock(string folder)
    {
        string path = Path.Combine(folder, "core-update.lock");
        if (CheckPath(path, false, true)) throw new Failure(Busy);
        try
        {
            return new FileStream(path, FileMode.CreateNew, FileAccess.ReadWrite,
                                  FileShare.None, 1, FileOptions.DeleteOnClose);
        }
        catch (IOException ex)
        {
            int code = System.Runtime.InteropServices.Marshal.GetHRForException(ex) & 0xffff;
            if (code == 32 || code == 33 || code == 80 || code == 183) throw new Failure(Busy);
            throw;
        }
    }

    static byte[] ReadFile(string path, int limit)
    {
        using (var stream = File.OpenRead(path)) return ReadLimited(stream, limit, BadLocal);
    }

    static Release[] Pointer(string path, int max, string component)
    {
        string text;
        try { text = Utf8.GetString(ReadFile(path, 256)).Replace("\r\n", "\n"); }
        catch (DecoderFallbackException) { throw new Failure(BadLocal); }
        if (text.EndsWith("\n", StringComparison.Ordinal)) text = text.Substring(0, text.Length - 1);
        string[] lines = text.Split('\n');
        if (lines.Length > max) throw new Failure(BadLocal);
        var result = new Release[lines.Length];
        for (int i = 0; i < lines.Length; i++)
        {
            string[] fields = lines[i].Split(' ');
            if (fields.Length != 2) throw new Failure(BadLocal);
            result[i] = new Release(fields[0], fields[1], BadLocal, component);
        }
        return result;
    }

    static void CheckWheel(string folder, Release release)
    {
        string path = Path.Combine(folder, release.Filename);
        if (!CheckPath(path, false, true) || Digest(ReadFile(path, WheelLimit)) != release.Hash)
            throw new Failure(BadLocal);
    }

    static void Publish(string folder, string name, byte[] data)
    {
        string path = Path.Combine(folder, name);
        string temp = Path.Combine(folder, ".core-" + Guid.NewGuid().ToString("N") + ".tmp");
        bool created = false;
        try
        {
            using (var output = new FileStream(temp, FileMode.CreateNew, FileAccess.Write, FileShare.None))
            {
                created = true;
                output.Write(data, 0, data.Length);
                output.Flush(true);
            }
            if (CheckPath(path, false, true)) File.Replace(temp, path, null);
            else File.Move(temp, path);
            created = false;
        }
        finally { if (created) File.Delete(temp); }
    }

    static int Update(string folder, string component, string action, Release next, byte[] wheel,
                      Func<Uri, int, int, byte[]> get)
    {
        string prefix = component == "core" ? "core-" : "";
        string activeName = prefix + "active.txt";
        string path = Path.Combine(folder, activeName);
        bool active = CheckPath(path, false, true);
        Release bundled = Pointer(Path.Combine(folder, prefix + "bundled.txt"), 1, component)[0];
        if (action == "reset" || (action == "rollback" && !active))
        {
            CheckWheel(folder, bundled);
            if (active) File.Delete(path);
            return 0;
        }
        Release[] current = active ? Pointer(path, 2, component) : new[] { bundled };
        if (action == "rollback")
        {
            Release previous = current.Length == 2 ? current[1] : bundled;
            if (component != "core" && new Version(previous.Version) < new Version(bundled.Version))
                throw new Failure(BadLocal);
            CheckWheel(folder, previous);
            if (previous.ToString() == bundled.ToString()) File.Delete(path);
            else Publish(folder, activeName, Utf8.GetBytes(previous + "\n"));
            return 0;
        }
        if (component == "core")
        {
            int size;
            Uri index = new Uri("https://pypi.org/pypi/scientific-core/" + next.Version + "/json");
            Uri url = VerifyMetadata(get(index, JsonLimit, Metadata), next, out size);
            wheel = get(url, size, BadWheel);
            if (wheel.Length != size || Digest(wheel) != next.Hash) throw new Failure(BadWheel);
        }
        else if (new Version(next.Version) <= new Version(current[0].Version) ||
                 new Version(next.Version) <= new Version(bundled.Version))
            throw new Failure(InvalidArgs);
        if (next.ToString() != current[0].ToString()) CheckWheel(folder, current[0]);
        // Never replace a different release under an existing filename.
        if (CheckPath(Path.Combine(folder, next.Filename), false, true)) CheckWheel(folder, next);
        else Publish(folder, next.Filename, wheel);
        if (next.ToString() == current[0].ToString()) return 0;
        if (next.ToString() == bundled.ToString()) File.Delete(path);
        else Publish(folder, activeName, Utf8.GetBytes(next + "\n" + current[0] + "\n"));
        return 0;
    }

    static int Elevate(string root, string[] args)
    {
        string exe = Path.Combine(root, "CoreUpdater.exe");
        if (!String.Equals(Application.ExecutablePath, exe, StringComparison.OrdinalIgnoreCase))
            throw new Failure(BadPath);
        CheckPath(exe, false, false);
        // The sole path argument is validated, contains no quotes and ends in .whl.
        string command = args[0] == "set-component"
            ? String.Join(" ", args, 0, 4) + " \"" + args[4] + "\"" : String.Join(" ", args);
        var start = new ProcessStartInfo(exe, command)
        {
            WorkingDirectory = root, Verb = "runas", UseShellExecute = true
        };
        using (Process child = Process.Start(start))
        {
            if (child == null) return Unexpected;
            child.WaitForExit();
            return child.ExitCode;
        }
    }

    internal static int Run(string root, string programFiles, string[] args, Func<Uri, int, int, byte[]> get)
    {
        try
        {
            bool request = args.Length > 0 && args[0] == "request";
            if (request)
            {
                var tokens = new string[args.Length - 1];
                Array.Copy(args, 1, tokens, 0, tokens.Length);
                args = tokens;
            }
            if (args.Length == 0) return InvalidArgs;
            Release next = null;
            byte[] wheel = null;
            string component = "core", action = args[0];
            if (args.Length == 3 && action == "install") next = new Release(args[1], args[2], InvalidArgs);
            else if ((args.Length == 5 && action == "set-component") ||
                     (args.Length == 2 && (action == "revert-component" || action == "reset-component"
                                          || action == "remove-component")))
            {
                component = args[1];
                if (component != "shell" && !IsPlugin(component)) return InvalidArgs;
                if (action == "remove-component")
                {
                    if (!IsPlugin(component)) return InvalidArgs;
                }
                else if (action == "set-component")
                {
                    next = new Release(args[2], args[3], InvalidArgs, component);
                    action = "install";
                }
                else action = action == "revert-component" ? "rollback" : "reset";
            }
            else if (args.Length != 1 || (action != "rollback" && action != "reset")) return InvalidArgs;
            string core = CoreFolder(root, programFiles);
            if (component != "core" && next != null) wheel = LocalWheel(args[4], next);
            if (request)
            {
                using (WindowsIdentity identity = WindowsIdentity.GetCurrent())
                    if (!new WindowsPrincipal(identity).IsInRole(WindowsBuiltInRole.Administrator))
                        return Elevate(root, args);
            }
            using (Lock(core))
            {
                string folder = component == "core" ? core : ComponentFolder(root, component, next, wheel);
                if (action == "remove-component") return RemovePlugin(folder, component);
                return folder == null ? 0 : Update(folder, component, action, next, wheel, get);
            }
        }
        catch (Failure ex) { return ex.Code; }
        catch (Win32Exception ex) { return ex.NativeErrorCode == 1223 ? Cancelled : Disk; }
        catch (UnauthorizedAccessException) { return Disk; }
        catch (IOException) { return Disk; }
        catch (Exception) { return Unexpected; }
    }

    [STAThread]
    static int Main(string[] args)
    {
        string root = AppDomain.CurrentDomain.BaseDirectory;
        string programFiles = Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles);
        if (args.Length != 0) return Run(root, programFiles, args, Download);
        const string title = "Ablate · Scientific Core";
        if (MessageBox.Show("Вернуться к комплектной версии ядра Ablate?\nПроекты сохранятся.",
                            title, MessageBoxButtons.YesNo, MessageBoxIcon.Question,
                            MessageBoxDefaultButton.Button2) != DialogResult.Yes) return Cancelled;
        int result = Run(root, programFiles, new[] { "request", "reset" }, Download);
        if (result != Cancelled)
            MessageBox.Show(result == 0 ? "Комплектное ядро выбрано. Откройте Ablate заново." :
                "Не удалось восстановить ядро. Код " + result + ". Проверьте установку Ablate.", title,
                MessageBoxButtons.OK, result == 0 ? MessageBoxIcon.Information : MessageBoxIcon.Error);
        return result;
    }
}
