using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Markup;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using Forms = System.Windows.Forms;

internal sealed class Setup
{
    const string Title = "Установка Сверки";
    readonly Window window;
    readonly string current;
    readonly string source = AppDomain.CurrentDomain.BaseDirectory;
    CancellationTokenSource cancellation;
    bool finished, committing;

    [StructLayout(LayoutKind.Sequential)]
    sealed class Memory
    {
        public uint Size = 64, Load;
        public ulong Total, Available, Swap, FreeSwap, Virtual, FreeVirtual, Extended;
    }
    [DllImport("kernel32.dll")]
    static extern bool GlobalMemoryStatusEx([In, Out] Memory mem);

    T Get<T>(string name) where T : FrameworkElement { return (T)window.FindName(name); }
    string Folder { get { return Get<TextBox>("Folder").Text; } }
    string Mode {
        get {
            if (Get<RadioButton>("Light").IsChecked == true) return "qwen3-1.7b";
            if (Get<RadioButton>("Full").IsChecked == true) return "qwen3.5-4b";
            return "rules";
        }
    }

    Setup(bool sample)
    {
        using (var stream = Install.Resource("wizard")) window = (Window)XamlReader.Load(stream);
        current = sample ? null : Install.Existing();
        window.Title = (current == null ? Title : "Обновление Сверки") + " " + Build.Version;
        Get<TextBlock>("Brand").Text = "Сверка " + Build.Version;
        string path = current ?? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"Programs","Sverka");
        Get<TextBox>("Folder").Text = sample ? @"C:\Users\User\AppData\Local\Programs\Sverka" : path;
        var info = new Memory();
        int ram = sample ? 16 : GlobalMemoryStatusEx(info) ? (int)Math.Round(info.Total / 1073741824.0) : 0;
        string pick = ram >= 12 ? "Full" : ram >= 8 ? "Light" : "Rules";
        string advice = pick == "Full" ? "Qwen3.5 4B" : pick == "Light" ? "Qwen3 1.7B" : "проверку без модели";
        Get<TextBlock>("Advice").Text = "Рекомендуем " + advice + (ram > 0 ? " с учётом объёма памяти компьютера (" + ram + " ГБ)." : ".");
        if (current != null) {
            Get<TextBlock>("Advice").Text = "Версия " + Build.Version + " сохранит вашу базу и загруженные модели.";
            Get<TextBlock>("ResultTitle").Text = "Обновление завершено";
            var profile = Path.Combine(current, "program", "profile.txt");
            if (File.Exists(profile) && new FileInfo(profile).Length < 100) {
                string saved = File.ReadAllText(profile).Trim();
                pick = saved == "qwen3.5-4b" ? "Full" : saved == "qwen3-1.7b" ? "Light" : "Rules";
            }
            Get<Button>("Browse").IsEnabled = false;
            Get<CheckBox>("Shortcut").IsChecked = File.Exists(Install.Link(Environment.SpecialFolder.DesktopDirectory));
        }
        foreach (var name in new[] {"Rules","Light","Full"})
            Get<RadioButton>(name).Checked += delegate { Capacity(); };
        Get<RadioButton>(pick).IsChecked = true;
        Get<Button>("Browse").Click += delegate {
            using (var dialog = new Forms.FolderBrowserDialog()) {
                dialog.Description = "В выбранной папке будет создан каталог Sverka.";
                if (dialog.ShowDialog() != Forms.DialogResult.OK) return;
                var dir = new DirectoryInfo(dialog.SelectedPath);
                Get<TextBox>("Folder").Text = dir.Name.Equals("Sverka", StringComparison.OrdinalIgnoreCase)
                    ? dir.FullName : Path.Combine(dir.FullName, "Sverka");
                Capacity();
            }
        };
        Get<Button>("Secondary").Click += delegate { window.Close(); };
        Get<Button>("Primary").Click += delegate {
            if (!finished) Run();
            else {
                if (Get<CheckBox>("StartNow").IsChecked == true) {
                    var pathToProgram = Path.Combine(Folder, "program");
                    try {
                        Process.Start(new ProcessStartInfo(Path.Combine(pathToProgram,"Sverka.exe")) {
                            UseShellExecute = false, WorkingDirectory = pathToProgram
                        });
                    }
                    catch { Warn("Программа установлена. Запустите Сверку через меню «Пуск»."); }
                }
                window.Close();
            }
        };
        window.Closing += delegate(object sender, System.ComponentModel.CancelEventArgs e) {
            if (cancellation == null) return;
            e.Cancel = true;
            if (committing || cancellation.IsCancellationRequested) return;
            cancellation.Cancel();
            Get<Button>("Secondary").IsEnabled = false;
            Get<TextBlock>("Detail").Text = "Отменяем установку. Подождите несколько секунд.";
        };
        Select("Options");
    }

    void Warn(string message) { MessageBox.Show(window, message, Title, MessageBoxButton.OK, MessageBoxImage.Warning); }

    void Capacity()
    {
        string text;
        try {
            var disk = new DriveInfo(Path.GetPathRoot(Folder));
            long need = Install.Need(Mode, Folder);
            text = String.Format("Нужно {0:F2} ГБ  ·  Свободно {1:F1} ГБ", need / 1e9, disk.AvailableFreeSpace / 1e9);
        }
        catch { text = "Проверьте доступ к выбранной папке."; }
        Get<TextBlock>("Space").Text = text;
    }

    void Select(string page)
    {
        foreach (string name in new[] {"Options","Installing","Finish"})
            Get<Grid>(name).Visibility = name == page ? Visibility.Visible : Visibility.Collapsed;
        Get<Button>("Primary").Content = page == "Finish" ? "Готово" : current == null ? "Установить" : "Обновить";
        Get<Button>("Primary").Visibility = page == "Installing" ? Visibility.Collapsed : Visibility.Visible;
        Get<Button>("Secondary").Visibility = page == "Finish" ? Visibility.Collapsed : Visibility.Visible;
        Get<Button>("Secondary").IsEnabled = !committing;
    }

    void Progress(int value, string step, string detail)
    {
        window.Dispatcher.Invoke(new Action(delegate {
            if (cancellation != null && cancellation.IsCancellationRequested) return;
            Get<ProgressBar>("Bar").Value = value;
            Get<TextBlock>("Step").Text = step;
            Get<TextBlock>("Detail").Text = detail;
            if (value >= 98) {
                committing = true;
                Get<Button>("Secondary").IsEnabled = false;
            }
        }));
    }

    async void Run()
    {
        if (cancellation != null) return;
        cancellation = new CancellationTokenSource();
        var token = cancellation.Token;
        Select("Installing");
        Progress(0, "Готовим установку", "Проверяем папку и свободное место.");
        string problem = null;
        try {
            var work = new Install(Folder, Mode, Get<CheckBox>("Shortcut").IsChecked == true, false, source, Progress, token);
            await Task.Run((Action)work.Run);
            finished = true;
            string mode = Mode == "rules" ? "проверка по правилам" : Mode == "qwen3-1.7b" ? "Qwen3 1.7B" : "Qwen3.5 4B";
            Get<TextBlock>("ResultText").Text = "Выбранный режим — " + mode + ". Сверка откроется в браузере. Для завершения работы используйте значок в области уведомлений." +
                (work.Warning.Length > 0 ? "\n" + work.Warning : "");
        }
        catch (InvalidDataException ex) { problem = ex.Message; }
        catch (System.Net.WebException) { problem = "Не удалось загрузить модель с Hugging Face. Проверьте подключение и повторите установку или выберите «Без модели»."; }
        catch (UnauthorizedAccessException) { problem = "Нет доступа к папке установки. Выберите папку в своём профиле."; }
        catch (PathTooLongException) { problem = "Слишком длинный путь. Выберите папку ближе к корню диска."; }
        catch (OperationCanceledException) { }
        catch (Exception) { problem = "Не удалось завершить установку. Проверьте права на запись и свободное место на диске."; }
        finally {
            cancellation.Dispose();
            cancellation = null;
            committing = false;
        }
        if (finished) Select("Finish");
        else {
            Select("Options");
            Capacity();
            if (problem != null && !token.IsCancellationRequested) Warn(problem);
        }
    }

    void Render(string path)
    {
        var grid = (FrameworkElement)window.Content;
        var size = new Size(744, 584);
        grid.Measure(size);
        grid.Arrange(new Rect(size));
        grid.UpdateLayout();
        var bitmap = new RenderTargetBitmap(744,584,96,96,PixelFormats.Pbgra32);
        bitmap.Render(grid);
        var encoder = new PngBitmapEncoder();
        encoder.Frames.Add(BitmapFrame.Create(bitmap));
        using (var file = File.Open(path,FileMode.CreateNew)) encoder.Save(file);
    }

    [STAThread]
    static int Main(string[] args)
    {
        try {
            if (args.Length == 2 && args[0] == "--render") {
                var app = new Setup(true);
                app.Render(args[1]);
                return 0;
            }
            if ((args.Length == 3 || args.Length == 4) && args[0] == "--test-install") {
                var work = new Install(args[1],args[2],false,true,args.Length == 4 ? args[3] : AppDomain.CurrentDomain.BaseDirectory,
                    delegate(int value, string step, string detail) {}, CancellationToken.None);
                work.Run();
                return 0;
            }
            if (args.Length != 0) return 2;
            bool first;
            using (var mutex = new Mutex(false, @"Local\SverkaInstaller", out first)) {
                if (!first) {
                    MessageBox.Show("Установка или удаление Сверки уже выполняется.", Title);
                    return 2;
                }
                var app = new Setup(false);
                app.window.ShowDialog();
            }
            return 0;
        }
        catch (Exception ex) {
            if (args.Length != 0) Console.Error.WriteLine(ex);
            else MessageBox.Show("Не удалось открыть мастер установки. Проверьте наличие .NET Framework 4.8 и целостность установщика.", Title);
            return 1;
        }
    }
}
