// Сборка для текущего пользователя, x64, .NET Framework 4.8, UTF-8.
using Microsoft.Win32;
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;

internal static class Uninstall
{
    const string KeyName = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\SverkaDesktop";
    const string Title = "Удаление «Сверки»";
    const string Invalid = "Не удалось подтвердить состав или расположение программы. Восстановите установку «Сверки» и повторите удаление.";
    static readonly StringComparer Paths = StringComparer.OrdinalIgnoreCase;
    static readonly UTF8Encoding Utf8 = new UTF8Encoding(false, true);

    static void Check(bool valid)
    {
        if (!valid) throw new InvalidDataException(Invalid);
    }

    static string Hash(byte[] bytes)
    {
        using (var sha = SHA256.Create())
            return BitConverter.ToString(sha.ComputeHash(bytes)).Replace("-", "");
    }

    static void RequireRegular(string path, bool directory)
    {
        var attrs = File.GetAttributes(path);
        Check((attrs & FileAttributes.ReparsePoint) == 0 &&
              ((attrs & FileAttributes.Directory) != 0) == directory);
    }

    static string Root()
    {
        using (var key = Registry.CurrentUser.OpenSubKey(KeyName))
        {
            Check(key != null);
            var value = key.GetValue("InstallLocation", null, RegistryValueOptions.DoNotExpandEnvironmentNames) as string;
            Check(!String.IsNullOrWhiteSpace(value) && Regex.IsMatch(value, @"^[A-Za-z]:\\"));
            string path = value.TrimEnd('\\');
            Check(path.Length > 3 && Paths.Equals(path, Path.GetFullPath(path)));
            for (var dir = new DirectoryInfo(path); dir != null; dir = dir.Parent)
                RequireRegular(dir.FullName, true);
            return path;
        }
    }

    static string ProgramPath(string root)
    {
        var path = Path.Combine(root, "program");
        RequireRegular(path, true);
        var marker = Path.Combine(path, "sverka.id");
        RequireRegular(marker, false);
        Check(File.ReadAllText(marker, Utf8).TrimEnd('\n', '\r') == "SverkaDesktop-v1");
        RequireRegular(Path.Combine(path, "Uninstall.exe"), false);
        return path;
    }

    static List<string> FilesToRemove(string root, string program)
    {
        var manifest = Path.Combine(program, "installed.txt");
        RequireRegular(manifest, false);
        Check(new FileInfo(manifest).Length <= 16 * 1024 * 1024);
        var bytes = File.ReadAllBytes(manifest);
        using (var key = Registry.CurrentUser.OpenSubKey(KeyName))
        {
            Check(key != null && Paths.Equals(Root(), root));
            Check(Paths.Equals(Hash(bytes), key.GetValue("InstallManifestSHA256") as string));
        }
        var seen = new HashSet<string>(Paths);
        var files = new List<string>();
        var text = Utf8.GetString(bytes).TrimStart('\uFEFF');
        using (var reader = new StringReader(text))
        {
            string item;
            while ((item = reader.ReadLine()) != null)
            {
                if (item.Length == 0) continue;
                Check(item.IndexOf('\\') < 0 && !Path.IsPathRooted(item) && seen.Add(item));
                Check(!Paths.Equals(item, "installed.txt"));
                string[] parts = item.Split('/');
                Check(!Paths.Equals(parts[0], "instance") && !Paths.Equals(parts[0], "models"));
                foreach (string part in parts)
                    Check(part.Length > 0 && !part.EndsWith(".") && !part.EndsWith(" ") &&
                          part.IndexOfAny(Path.GetInvalidFileNameChars()) < 0 &&
                          !Regex.IsMatch(part, @"^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(\.|$)", RegexOptions.IgnoreCase));
                string path = Path.Combine(program, item.Replace('/', '\\'));
                Check(Paths.Equals(path, Path.GetFullPath(path)) &&
                      path.StartsWith(program + "\\", StringComparison.OrdinalIgnoreCase));
                if (!Paths.Equals(item, "sverka.id") && !Paths.Equals(item, "Uninstall.exe"))
                    files.Add(path);
            }
        }
        Check(seen.Contains("Sverka.exe") && seen.Contains("Uninstall.exe") && seen.Contains("sverka.id"));
        return files;
    }

    // Проверяем компоненты сверху вниз, включая уже частично удалённую установку.
    static bool RegularEntry(string program, string path)
    {
        var parent = Path.GetDirectoryName(path);
        if (!Paths.Equals(parent, program) && !RegularDirectory(program, parent)) return false;
        try { RequireRegular(path, false); return true; }
        catch (FileNotFoundException) { return false; }
        catch (DirectoryNotFoundException) { return false; }
    }

    static bool RegularDirectory(string program, string path)
    {
        if (Paths.Equals(program, path)) { RequireRegular(path, true); return true; }
        Check(path.StartsWith(program + "\\", StringComparison.OrdinalIgnoreCase));
        if (!RegularDirectory(program, Path.GetDirectoryName(path))) return false;
        try { RequireRegular(path, true); return true; }
        catch (FileNotFoundException) { return false; }
        catch (DirectoryNotFoundException) { return false; }
    }

    static void RemoveShortcut(Environment.SpecialFolder folder, string target)
    {
        string directory = Environment.GetFolderPath(folder);
        if (String.IsNullOrEmpty(directory)) return;
        string link = Path.Combine(directory, "Сверка.lnk");
        if (!File.Exists(link)) return;
        try
        {
            RequireRegular(directory, true);
            RequireRegular(link, false);
            var type = Type.GetTypeFromProgID("WScript.Shell", true);
            object shell = Activator.CreateInstance(type);
            object shortcut = null;
            try
            {
                shortcut = type.InvokeMember("CreateShortcut", BindingFlags.InvokeMethod, null, shell, new object[] { link });
                string stored = shortcut.GetType().InvokeMember("TargetPath", BindingFlags.GetProperty, null, shortcut, null) as string;
                if (Paths.Equals(stored, target)) File.Delete(link);
            }
            finally
            {
                if (shortcut != null) Marshal.FinalReleaseComObject(shortcut);
                Marshal.FinalReleaseComObject(shell);
            }
        }
        catch (Exception) { /* Сохраняем ярлык, если проверка его цели невозможна. */ }
    }

    static void RemoveProgram(string root, string program, List<string> files)
    {
        var folders = new HashSet<string>(Paths);
        foreach (string path in files)
        {
            if (!RegularEntry(program, path)) continue;
            File.Delete(path);
            for (string dir = Path.GetDirectoryName(path); !Paths.Equals(dir, program); dir = Path.GetDirectoryName(dir))
                folders.Add(dir);
        }
        var nested = new List<string>(folders);
        nested.Sort(delegate(string a, string b) { return b.Length.CompareTo(a.Length); });
        foreach (string path in nested)
        {
            if (RegularDirectory(program, path) && Directory.GetFileSystemEntries(path).Length == 0)
                Directory.Delete(path, false);
        }
        Check(Paths.Equals(root, Root()) && Paths.Equals(program, ProgramPath(root)));
        string exe = Path.Combine(program, "Sverka.exe");
        RemoveShortcut(Environment.SpecialFolder.Programs, exe);
        RemoveShortcut(Environment.SpecialFolder.DesktopDirectory, exe);
        File.Delete(Path.Combine(program, "Uninstall.exe"));
        File.Delete(Path.Combine(program, "installed.txt"));
        File.Delete(Path.Combine(program, "sverka.id"));
        if (Directory.GetFileSystemEntries(program).Length == 0) Directory.Delete(program, false);
        Registry.CurrentUser.DeleteSubKey(KeyName, false);
    }

    static int Confirm()
    {
        bool installFree, appFree;
        using (var install = new Mutex(false, @"Local\SverkaInstaller", out installFree))
        using (var app = new Mutex(false, @"Local\SverkaDesktopMain", out appFree))
        {
            if (!installFree || !appFree)
            {
                MessageBox.Show("Завершите работу «Сверки» через значок в области уведомлений и закройте установщик. Затем повторите удаление.",
                    Title, MessageBoxButtons.OK, MessageBoxIcon.Information);
                return 3;
            }
            string root = Root();
            string program = ProgramPath(root);
            string original = Path.Combine(program, "Uninstall.exe");
            Check(Paths.Equals(Hash(File.ReadAllBytes(original)), Hash(File.ReadAllBytes(Application.ExecutablePath))));
            var files = FilesToRemove(root, program);
            foreach (var path in files) RegularEntry(program, path);
            string question = "Удалить приложение «Сверка» и его ярлыки?\n\nПапка приложения\n" +
                program + "\n\nУчётные записи, история проверок, документы и скачанные модели сохранятся в папках\n" +
                Path.Combine(root, "instance") + "\n" + Path.Combine(root, "models") + ".";
            if (MessageBox.Show(question, Title, MessageBoxButtons.YesNo, MessageBoxIcon.Question,
                                MessageBoxDefaultButton.Button2) != DialogResult.Yes) return 0;
            Check(Paths.Equals(root, Root()) && Paths.Equals(program, ProgramPath(root)));
            Check(Hash(File.ReadAllBytes(original)) == Hash(File.ReadAllBytes(Application.ExecutablePath)));
            RemoveProgram(root, program, FilesToRemove(root, program));
            MessageBox.Show("«Сверка» удалена. Данные и модели сохранены.", Title,
                            MessageBoxButtons.OK, MessageBoxIcon.Information);
            return 0;
        }
    }

    [STAThread]
    static int Main(string[] args)
    {
        Application.EnableVisualStyles();
        try
        {
            if (args.Length == 0)
            {
                string original = Path.Combine(ProgramPath(Root()), "Uninstall.exe");
                Check(Paths.Equals(original, Application.ExecutablePath));
                var copy = Path.Combine(Path.GetTempPath(), "Sverka-Uninstall-" + Guid.NewGuid().ToString("N") + ".exe");
                File.Copy(original, copy, false);
                using (var started = Process.Start(new ProcessStartInfo(copy, "--confirm")
                    { UseShellExecute = false, CreateNoWindow = true, WorkingDirectory = Environment.SystemDirectory }))
                    Check(started != null);
                return 0;
            }
            Check(args.Length == 1 && args[0] == "--confirm");
            Check(Paths.Equals(Path.GetDirectoryName(Application.ExecutablePath), Path.GetTempPath().TrimEnd('\\')) &&
                  Regex.IsMatch(Path.GetFileName(Application.ExecutablePath), @"^Sverka-Uninstall-[0-9a-f]{32}\.exe$"));
            return Confirm();
        }
        catch (Exception ex)
        {
            MessageBox.Show(ex is InvalidDataException ? Invalid :
                "Не удалось завершить удаление. Закройте приложение, проверьте доступ к папке установки и повторите попытку. Данные и модели остаются на компьютере.",
                Title, MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return 1;
        }
    }
}
