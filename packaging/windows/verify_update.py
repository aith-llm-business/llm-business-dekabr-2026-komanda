"""Проверка обновления и удаления в новой временной папке рядом с payload.zip.

Реальные методы установщика работают с реестром в памяти и ярлыками внутри
временной папки. В проверку не входят диалоги и запуск из панели Windows.
Используйте только собственный архив, собранный build.py.
"""

import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
HARNESS = r"""
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Threading;
using Microsoft.Win32;

static class Build {
    public const string Digest = "DIGEST_OF_PAYLOAD";
    public const string Version = "1.0.0";
}

// В этой сборке ключ установки хранится только до завершения процесса.
sealed class MemoryKey : IDisposable {
    readonly Dictionary<string, object> values = new Dictionary<string, object>();
    public bool Fail;
    public void Dispose() {}
    public MemoryKey OpenSubKey(string path) { return values.Count == 0 ? null : this; }
    public MemoryKey CreateSubKey(string path) { return this; }
    public void DeleteSubKey(string path, bool required) { values.Clear(); }
    public object GetValue(string name, object fallback = null,
                           RegistryValueOptions options = RegistryValueOptions.None) {
        object item;
        return values.TryGetValue(name, out item) ? item : fallback;
    }
    public void SetValue(string name, object value) {
        if (Fail && name == "Publisher") {
            Fail = false;
            throw new IOException("qa-rollback");
        }
        values[name] = value;
    }
    public void DeleteValue(string name, bool required) { values.Remove(name); }
}

internal static partial class Uninstall {
    internal static void RemoveForTest() {
        string root = Root();
        Qa.Expect(root == Qa.Home, "Каталог удаления");
        string program = ProgramPath(root);
        var files = FilesToRemove(root, program);
        foreach (var path in files) RegularEntry(program, path);
        RemoveProgram(root, program, files);
    }
}

static class Qa {
    public static readonly MemoryKey Store = new MemoryKey();
    public static readonly string Home = Path.Combine(Environment.CurrentDirectory, "Сверка тест");
    static readonly string Program = Path.Combine(Home, "program");
    static readonly string Sentinel = Guid.NewGuid().ToString();
    public static void Expect(bool ok, string step) {
        if (!ok) throw new Exception(step);
    }
    public static string Folder(Environment.SpecialFolder folder) {
        var path = Path.Combine(Environment.CurrentDirectory, folder.ToString());
        Directory.CreateDirectory(path);
        return path;
    }
    static void Run(bool desktop, bool abort = false) {
        using (var cts = new CancellationTokenSource()) {
            var install = new Install(Home, "rules", desktop, false, Environment.CurrentDirectory,
                (n, title, detail) => { if (abort && n >= 5) cts.Cancel(); }, cts.Token);
            install.Run();
            Expect(String.IsNullOrEmpty(install.Warning), install.Warning);
            Expect(Install.Existing() == Home && File.Exists(Path.Combine(Program, "Sverka.exe")), "Регистрация");
        }
    }
    static void Retained() {
        foreach (string file in new [] { @"instance\qa.sqlite3", @"models\qa.gguf" })
            Expect(File.ReadAllText(Path.Combine(Home, file)) == Sentinel, file);
        Expect(Directory.GetDirectories(Home, ".new-*").Length == 0, "Осталась распаковка");
    }
    static void Tampered(Action action) {
        try { action(); throw new Exception("Принят изменённый манифест"); }
        catch (InvalidDataException) {}
    }
    [STAThread]
    public static int Main() {
        Console.OutputEncoding = new System.Text.UTF8Encoding(false);
        try {
            Expect(!Directory.Exists(Home), "Требуется новая папка");
            Run(true);
            string start = Install.Link(Environment.SpecialFolder.Programs);
            string desktop = Install.Link(Environment.SpecialFolder.DesktopDirectory);
            Expect(File.Exists(start) && File.Exists(desktop), "Создание ярлыков");
            Console.WriteLine("OK 1. Установка в папку с кириллицей и пробелом, запуск сервера, два ярлыка.");
            foreach (string folder in new [] { "instance", "models" }) Directory.CreateDirectory(Path.Combine(Home, folder));
            File.WriteAllText(Path.Combine(Home, "instance", "qa.sqlite3"), Sentinel);
            File.WriteAllText(Path.Combine(Home, "models", "qa.gguf"), Sentinel);
            string unknown = Path.Combine(Program, "qa.txt");
            string version = Path.Combine(Program, "version.txt");
            string list = Path.Combine(Program, "installed.txt");
            File.WriteAllText(version, "0.9.9");
            File.WriteAllText(unknown, Sentinel);
            byte[] original = File.ReadAllBytes(list);
            File.AppendAllText(list, "qa.txt\n");
            Tampered(() => Run(false));
            Tampered(Uninstall.RemoveForTest);
            File.WriteAllBytes(list, original);
            Retained();
            Console.WriteLine("OK 2. Обновление и удаление остановлены при изменении манифеста.");
            try { Run(false, true); throw new Exception("Отмена проигнорирована"); }
            catch (OperationCanceledException) {}
            Retained();
            Expect(File.ReadAllText(version) == "0.9.9", "Версия после отмены");
            Console.WriteLine("OK 3. Отмена распаковки сохранила предыдущую версию.");
            Store.SetValue("DisplayVersion", "0.9.9");
            Store.Fail = true;
            try { Run(false); throw new Exception("Ошибка регистрации проигнорирована"); }
            catch (IOException e) { if (e.Message != "qa-rollback") throw; }
            Expect((string)Store.GetValue("DisplayVersion") == "0.9.9", "Откат регистрации");
            Expect(File.ReadAllText(version) == "0.9.9" && File.ReadAllText(unknown) == Sentinel, "Откат файлов");
            Retained();
            Console.WriteLine("OK 4. Сбой регистрации после замены файлов. Программа и запись установки восстановлены.");
            Run(false);
            Expect(File.ReadAllText(version) != "0.9.9", "Обновление файлов");
            Expect(!File.Exists(desktop) && File.Exists(start), "Обновление ярлыков");
            string oldFile = Path.Combine(Directory.GetDirectories(Home, ".previous-*").Single(), "qa.txt");
            Expect(File.ReadAllText(oldFile) == Sentinel, "Посторонний файл при обновлении");
            Retained();
            Console.WriteLine("OK 5. Обновление сохранило папки instance, models и неизвестный файл.");
            File.WriteAllText(unknown, Sentinel);
            Uninstall.RemoveForTest();
            Expect(!File.Exists(start) && !File.Exists(version) && Install.Existing() == null, "Удаление приложения");
            Expect(File.ReadAllText(oldFile) == Sentinel && File.ReadAllText(unknown) == Sentinel, "Неизвестные файлы");
            Expect(Directory.GetFiles(Program, "*", SearchOption.AllDirectories).Single() == unknown, "Состав оставшихся файлов");
            Retained();
            Console.WriteLine("OK 6. Удалены все файлы поставки и ярлык. Пользовательские файлы сохранены.");
            return 0;
        }
        catch (Exception e) { Console.WriteLine(e); return 1; }
    }
}
"""


def isolated_source(name):
    code = (HERE / name).read_text(encoding="utf-8-sig")
    code = code.replace("Registry.CurrentUser", "Qa.Store")
    code = code.replace("Environment.GetFolderPath(folder)", "Qa.Folder(folder)")
    code = code.replace("static class Uninstall", "static partial class Uninstall")
    if "Registry." in code or "Qa.Folder(folder)" not in code or "Qa.Store" not in code:
        raise RuntimeError(f"Проверьте изоляцию теста для {name}.")
    return code


def verify(out):
    payload = out / "payload.zip"
    checksum = hashlib.sha256(payload.read_bytes()).hexdigest()
    compiler = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    with tempfile.TemporaryDirectory(dir=out, prefix="qa-") as temporary:
        work = Path(temporary).resolve()
        if work.parent != out or len(str(work / "Сверка тест")) > 86:
            raise RuntimeError("Выберите короткий путь к каталогу сборки.")
        env = {name: os.environ[name] for name in (
            "SystemRoot", "WINDIR", "ComSpec", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE"
        ) if name in os.environ}
        for name in ("USERPROFILE", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP", "HOME"):
            env[name] = str(work)
        env["PATH"] = str(Path(env["SystemRoot"]) / "System32")
        for name in ("Install.cs", "Uninstall.cs"):
            (work / name).write_text(isolated_source(name), encoding="utf-8")
        (work / "Qa.cs").write_text(HARNESS.replace("DIGEST_OF_PAYLOAD", checksum), encoding="utf-8")
        references = ["Microsoft.CSharp", "System.Web.Extensions", "System.IO.Compression", "System.Windows.Forms"]
        subprocess.run([
            compiler, "/nologo", "/codepage:65001", "/target:exe", "/main:Qa", "/platform:x64",
            "/out:Qa.exe", *[f"/r:{ref}.dll" for ref in references], f"/resource:{payload},payload",
            f"/resource:{HERE.parents[1] / 'models.json'},models", "Install.cs", "Uninstall.cs", "Qa.cs"
        ], env=env, cwd=work, check=True, timeout=100)
        subprocess.run([work / "Qa.exe"], cwd=work, env=env, check=True, timeout=450)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path, help="Каталог с payload.zip")
    verify(parser.parse_args().out.resolve())
