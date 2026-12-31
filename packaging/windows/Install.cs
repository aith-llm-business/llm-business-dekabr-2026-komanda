using Microsoft.Win32;
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;

internal sealed class Model
{
    public string name { get; set; }
    public long size { get; set; }
    public string sha256 { get; set; }
    public string FileName { get { return name + "-Q4_K_M.gguf"; } }
}

internal sealed class Install
{
    const string KeyName = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\SverkaDesktop";
    const string Marker = "SverkaDesktop-v1";
    static readonly StringComparer Paths = StringComparer.OrdinalIgnoreCase;
    static readonly UTF8Encoding Text = new UTF8Encoding(false, true);
    static readonly Dictionary<string, Model> Models = ReadModels();
    readonly string root, profile, source;
    readonly bool shortcut, test;
    readonly Action<int,string,string> report;
    readonly CancellationToken cancel;
    readonly Model model;
    readonly List<string> files = new List<string>();
    internal string Warning = "";

    internal static Stream Resource(string name)
    {
        return Assembly.GetExecutingAssembly().GetManifestResourceStream(name);
    }

    static Dictionary<string, Model> ReadModels()
    {
        using (var stream = new StreamReader(Resource("models"), Text))
            return new JavaScriptSerializer().Deserialize<Dictionary<string, Model>>(stream.ReadToEnd());
    }

    internal static string Existing()
    {
        using (var key = Registry.CurrentUser.OpenSubKey(KeyName))
            return key == null ? null : key.GetValue("InstallLocation") as string;
    }

    internal static string Link(Environment.SpecialFolder folder)
    {
        return Path.Combine(Environment.GetFolderPath(folder), "Сверка.lnk");
    }

    internal static long Need(string profile, string path)
    {
        long need = 380000000L; // распаковка, файловая система и запас для первого запуска
        if (profile != "rules") {
            Model selected = Models[profile];
            string file = Path.Combine(path, "models", selected.FileName);
            if (!File.Exists(file)) {
                long part = File.Exists(file + ".part") ? new FileInfo(file + ".part").Length : 0;
                need += selected.size - Math.Min(selected.size, part);
            }
        }
        return need;
    }

    internal Install(string path, string choice, bool desktop, bool isolated, string from,
                     Action<int,string,string> progress, CancellationToken token)
    {
        root = Path.GetFullPath(path).TrimEnd('\\');
        profile = choice;
        if (choice != "rules" && choice != "qwen3-1.7b" && choice != "qwen3.5-4b")
            throw new InvalidDataException("Выберите режим проверки.");
        model = choice == "rules" ? null : Models[choice];
        shortcut = desktop;
        test = isolated;
        source = from;
        report = progress;
        cancel = token;
    }

    static string Hash(Stream stream)
    {
        using (var sha = SHA256.Create())
            return BitConverter.ToString(sha.ComputeHash(stream)).Replace("-", "").ToLowerInvariant();
    }

    static void Check(bool ok, string error)
    {
        if (!ok) throw new InvalidDataException(error);
    }

    static void Plain(string path)
    {
        Check((File.GetAttributes(path) & FileAttributes.ReparsePoint) == 0,
            "В папке установки есть ссылки или точки подключения. Выберите другую локальную папку.");
    }

    string[] ValidateRoot(string program)
    {
        const string folder = "Выберите отдельную папку на локальном диске с доступом для записи.";
        Check(root.Length > 3 && root.Length <= 86 && root[1] == ':' && root[2] == '\\' &&
              !root.Contains("\"") && !root.Substring(2).Contains(":"), folder + " Максимум 86 символов.");
        var drive = new DriveInfo(Path.GetPathRoot(root));
        Check(drive.DriveType == DriveType.Fixed, folder);
        for (var dir = new DirectoryInfo(root); dir != null; dir = dir.Parent) {
            if (dir.Exists) Plain(dir.FullName);
            Check(!Paths.Equals(dir.FullName, Environment.GetFolderPath(Environment.SpecialFolder.Windows)), folder);
        }
        Check(drive.AvailableFreeSpace >= Need(profile, root), "На выбранном диске недостаточно места.");
        if (test) Check(!Directory.Exists(root), "Для теста нужна новая папка.");
        if (!Directory.Exists(root)) return null;
        foreach (var child in Directory.GetFileSystemEntries(root)) {
            Plain(child);
            string name = Path.GetFileName(child);
            Check(Directory.Exists(child) && (name == "models" || name == "instance" ||
                name == "program" || name.StartsWith(".previous-") || name.StartsWith(".new-")), folder);
        }
        if (!Directory.Exists(program)) return null;
        const string changed = "Не удалось подтвердить предыдущую установку. Сохраните данные и проверьте папку программы.";
        Check(Paths.Equals(Existing(), root), changed);
        string list = Path.Combine(program, "installed.txt");
        string marker = Path.Combine(program, "sverka.id");
        Plain(marker);
        Plain(list);
        Check(File.ReadAllText(marker, Text) == Marker && new FileInfo(list).Length < 16777216, changed);
        using (var key = Registry.CurrentUser.OpenSubKey(KeyName))
        using (var stream = File.OpenRead(list)) {
            Check(key != null && Paths.Equals(Hash(stream), key.GetValue("InstallManifestSHA256") as string), changed);
            Version installed;
            Check(Version.TryParse(key.GetValue("DisplayVersion") as string, out installed), changed);
            Check(installed <= new Version(Build.Version),
                "Уже установлена более новая версия Сверки. Выберите актуальный установщик.");
        }
        var previous = File.ReadAllLines(list, Text);
        foreach (string file in previous) {
            string item = Under(program, file);
            for (var d = new DirectoryInfo(Path.GetDirectoryName(item)); d != null && !Paths.Equals(d.FullName, program); d = d.Parent)
                if (d.Exists) Plain(d.FullName);
        }
        return previous;
    }

    static string Under(string dir, string rel)
    {
        const string invalid = "Некорректный путь в составе программы.";
        Check(!String.IsNullOrEmpty(rel) && rel.IndexOfAny(new[] {'\\', ':'}) < 0 &&
              rel.Split('/').All(p => p.Length > 0 && !p.EndsWith(".") && !p.EndsWith(" ")), invalid);
        string full = Path.GetFullPath(Path.Combine(dir, rel.Replace('/', '\\')));
        Check(full.StartsWith(dir + "\\", StringComparison.OrdinalIgnoreCase), invalid);
        return full;
    }

    void Extract(string stage)
    {
        using (var data = Resource("payload")) {
            report(1, "Проверяем установщик", "Сверяем контрольную сумму архива.");
            Check(Hash(data) == Build.Digest, "Архив повреждён. Скачайте установщик ещё раз.");
            data.Position = 0;
            using (var zip = new ZipArchive(data, ZipArchiveMode.Read)) {
                int count = zip.Entries.Count;
                foreach (var entry in zip.Entries) {
                    cancel.ThrowIfCancellationRequested();
                    string path = Under(stage, entry.FullName);
                    Directory.CreateDirectory(Path.GetDirectoryName(path));
                    files.Add(entry.FullName);
                    using (var output = File.Open(path, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                    using (var input = entry.Open()) input.CopyTo(output);
                    if (files.Count % 40 == 0)
                        report(4 + (model == null ? 77 : 31) * files.Count / count, "Устанавливаем Сверку",
                               String.Format("Распаковано файлов {0} из {1}", files.Count, count));
                }
            }
        }
        File.WriteAllText(Path.Combine(stage,"profile.txt"), profile, Text);
        files.Add("profile.txt");
        File.WriteAllLines(Path.Combine(stage, "installed.txt"), files, Text);
        files.Add("installed.txt");
    }

    static void Cleanup(string stage, IEnumerable<string> owned)
    {
        if (!Directory.Exists(stage)) return;
        Plain(stage);
        var dirs = new HashSet<string>(Paths);
        foreach (string file in owned) {
            string path = Under(stage, file);
            for (string dir = Path.GetDirectoryName(path); !Paths.Equals(dir, stage); dir = Path.GetDirectoryName(dir)) {
                if (dirs.Add(dir) && Directory.Exists(dir)) Plain(dir);
            }
            if (File.Exists(path)) { Plain(path); File.Delete(path); }
        }
        dirs.Add(Path.Combine(stage,"instance"));
        dirs.Add(stage);
        foreach (string dir in dirs.OrderByDescending(s => s.Length)) {
            if (!Directory.Exists(dir)) continue;
            Plain(dir);
            if (Directory.GetFileSystemEntries(dir).Length == 0) Directory.Delete(dir);
        }
    }

    void Transfer(Stream data, string part, long offset)
    {
        byte[] buffer = new byte[262144];
        using (var dest = File.Open(part, offset == 0 ? FileMode.Create : FileMode.Append, FileAccess.Write, FileShare.None)) {
            long size = offset;
            var tick = Stopwatch.StartNew();
            int len;
            while ((len = data.Read(buffer, 0, buffer.Length)) > 0) {
                cancel.ThrowIfCancellationRequested();
                size += len;
                Check(size <= model.size, "Размер загруженной модели неверен.");
                dest.Write(buffer, 0, len);
                if (tick.ElapsedMilliseconds >= 180) {
                    report(36 + (int)(size * 48 / model.size), "Получаем " + model.name,
                          String.Format("{0:N0} из {1:N0} МБ", size / 1000000.0, model.size / 1000000.0));
                    tick.Restart();
                }
            }
        }
    }

    void Fetch(string part)
    {
        if (test) throw new InvalidDataException("Для проверки нужна локальная модель.");
        System.Net.ServicePointManager.SecurityProtocol = System.Net.SecurityProtocolType.Tls12;
        long offset = File.Exists(part) ? new FileInfo(part).Length : 0;
        var link = new Uri("https://huggingface.co/unsloth/" + model.name + "-GGUF/resolve/main/" + model.FileName + "?download=true");
        for (int i = 0; i < 8; ++i) {
            cancel.ThrowIfCancellationRequested();
            Check(link.Scheme == "https", "Ожидается HTTPS для загрузки модели.");
            var req = (System.Net.HttpWebRequest)System.Net.WebRequest.Create(link);
            req.Timeout = req.ReadWriteTimeout = 40000;
            req.AllowAutoRedirect = false;
            req.UserAgent = "Sverka/" + Build.Version;
            if (offset > 0) req.AddRange(offset);
            using (cancel.Register(req.Abort))
            using (var response = (System.Net.HttpWebResponse)req.GetResponse()) {
                int status = (int)response.StatusCode;
                if (status >= 300 && status < 400) {
                    link = new Uri(link, response.Headers["Location"]);
                    continue;
                }
                Check(status == 200 || status == 206, "Неожиданный ответ при загрузке модели.");
                if (status == 200) offset = 0;
                using (var input = response.GetResponseStream()) Transfer(input, part, offset);
                return;
            }
        }
        throw new InvalidDataException("Слишком много перенаправлений при загрузке модели.");
    }

    bool ValidModel(string file)
    {
        Plain(file);
        if (new FileInfo(file).Length != model.size) return false;
        report(85, "Проверяем " + model.name, "Сверяем размер файла и контрольную сумму SHA-256.");
        using (var input = File.OpenRead(file)) return Hash(input) == model.sha256;
    }

    void Weights()
    {
        if (model == null) return;
        string folder = Path.Combine(root, "models");
        Directory.CreateDirectory(folder);
        Plain(folder);
        string file = Path.Combine(folder, model.FileName);
        if (File.Exists(file)) {
            Check(ValidModel(file), "Файл модели в папке models повреждён. Переместите его и повторите установку.");
            return;
        }
        string local = Path.Combine(source, model.FileName);
        string part = file + ".part";
        if (File.Exists(part)) Plain(part);
        if (File.Exists(local)) {
            Plain(local);
            report(36, "Копируем " + model.name, "Используем локальную копию модели.");
            Check(new FileInfo(local).Length == model.size, "Проверьте размер файла модели рядом с установщиком.");
            using (var input = File.OpenRead(local)) Transfer(input, part, 0);
        }
        else if (!File.Exists(part) || new FileInfo(part).Length < model.size) {
            report(36, "Загружаем " + model.name, "Подключаемся к Hugging Face.");
            Fetch(part);
        }
        if (new FileInfo(part).Length < model.size)
            throw new InvalidDataException("Загрузка модели прервана. Нажмите «Установить» ещё раз, чтобы продолжить.");
        if (!ValidModel(part)) {
            File.Delete(part);
            throw new InvalidDataException("Контрольная сумма модели неверна. Повторите загрузку или выберите «Без модели».");
        }
        File.Move(part, file);
    }

    static void CheckServer(string dir)
    {
        var start = new ProcessStartInfo(Path.Combine(dir, "Sverka.exe"), "--smoke") {
            WorkingDirectory = dir, UseShellExecute = false, CreateNoWindow = true
        };
        using (var process = Process.Start(start)) {
            if (!process.WaitForExit(85000)) {
                process.Kill();
                throw new InvalidDataException("Превышено время ожидания запуска локального сервера.");
            }
            Check(process.ExitCode == 0, "Не удалось запустить локальный сервер. Код проверки " + process.ExitCode + ".");
        }
    }

    void Register(string program)
    {
        string digest;
        using (var list = File.OpenRead(Path.Combine(program,"installed.txt"))) digest = Hash(list);
        var values = new Dictionary<string, object> {
            {"InstallLocation",root}, {"DisplayVersion",Build.Version}, {"Publisher","Сверка"},
            {"DisplayIcon",Path.Combine(program,"Sverka.exe")}, {"NoModify",1}, {"NoRepair",1},
            {"UninstallString","\"" + Path.Combine(program, "Uninstall.exe") + "\""},
            {"InstallManifestSHA256",digest}, {"DisplayName","Сверка"}
        };
        using (var key = Registry.CurrentUser.CreateSubKey(KeyName)) {
            var old = values.Keys.ToDictionary(k => k, k => key.GetValue(k));
            try {
                foreach (var pair in values) key.SetValue(pair.Key, pair.Value);
            }
            catch {
                foreach (var pair in old) {
                    if (pair.Value == null) key.DeleteValue(pair.Key, false);
                    else key.SetValue(pair.Key, pair.Value);
                }
                throw;
            }
        }
    }

    void Shortcut(string program, Environment.SpecialFolder folder, bool enabled)
    {
        try {
            string target = Path.Combine(program, "Sverka.exe");
            string link = Link(folder);
            Check(Path.IsPathRooted(link), "Нет папки ярлыков.");
            dynamic shell = Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell", true));
            if (File.Exists(link)) Plain(link);
            dynamic item = shell.CreateShortcut(link);
            if (File.Exists(link) && !Paths.Equals((string)item.TargetPath, target)) {
                if (enabled) Warning = "Ярлык с таким именем уже занят. Запустите program\\Sverka.exe из папки установки.";
                return;
            }
            if (!enabled) { if (File.Exists(link)) File.Delete(link); return; }
            item.TargetPath = target;
            item.WorkingDirectory = program;
            item.Description = "Сверка · проверка договоров";
            item.IconLocation = target + ",0";
            item.Save();
        }
        catch { Warning = "Не удалось настроить ярлык. Запустите program\\Sverka.exe из папки установки."; }
    }

    internal void Run()
    {
        bool free;
        using (var app = new Mutex(false, @"Local\SverkaDesktopMain", out free)) {
            Check(free, "Закройте «Сверку» через значок в области уведомлений и повторите установку.");
            string program = Path.Combine(root, "program");
            string[] old = ValidateRoot(program);
            Directory.CreateDirectory(root);
            string id = Guid.NewGuid().ToString("N").Substring(0, 12);
            string stage = Path.Combine(root, ".new-" + id);
            string previous = Path.Combine(root, ".previous-" + id);
            Check(!Directory.Exists(stage) && !Directory.Exists(previous), "Повторите установку.");
            Directory.CreateDirectory(stage);
            try {
                Extract(stage);
                cancel.ThrowIfCancellationRequested();
                Weights();
                cancel.ThrowIfCancellationRequested();
                report(91, "Проверяем запуск", "Запускаем локальный сервер с временной базой и проверяем ответ.");
                CheckServer(stage);
                cancel.ThrowIfCancellationRequested();
                report(98, "Завершаем установку", "Сохраняем выбранный режим проверки.");
                if (old != null) Directory.Move(program, previous);
                try {
                    Directory.Move(stage, program);
                    try { if (!test) Register(program); }
                    catch { Directory.Move(program, stage); throw; }
                }
                catch {
                    if (old != null && !Directory.Exists(program)) Directory.Move(previous, program);
                    throw;
                }
                if (!test) {
                    Shortcut(program, Environment.SpecialFolder.Programs, true);
                    Shortcut(program, Environment.SpecialFolder.DesktopDirectory, shortcut);
                }
                if (old != null) {
                    try { Cleanup(previous, old.Concat(new[] { "installed.txt" })); }
                    catch { Warning += " Файлы предыдущей версии сохранены в папке установки."; }
                }
                report(100, "Готово", "");
            }
            finally {
                if (Directory.Exists(stage)) Cleanup(stage, files);
            }
        }
    }
}
