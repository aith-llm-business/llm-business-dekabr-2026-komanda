// Сверка для Windows x64. Компилировать как winexe, .NET Framework 4.8, UTF-8.
using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32.SafeHandles;

namespace SverkaDesktop
{
    internal static class Launcher
    {
        internal static readonly string Root = AppDomain.CurrentDomain.BaseDirectory;
        internal const string AppName = "Сверка";
        internal const int Port = 18741;
        const string MutexName = @"Local\SverkaDesktopMain";
        const string OpenEventName = @"Local\SverkaDesktopOpen";
        const string Busy = "Порт 18741 уже занят. Закройте другую копию «Сверки» или приложение, которое использует этот порт, и повторите запуск.";

        [STAThread]
        static int Main(string[] args)
        {
            bool smoke = args.Length == 1 && args[0] == "--smoke";
            if (!smoke && args.Length != 0) return 2;
            try
            {
                if (smoke) return Smoke();
                Application.EnableVisualStyles();
                Application.SetCompatibleTextRenderingDefault(false);
                Application.SetUnhandledExceptionMode(UnhandledExceptionMode.ThrowException);
                bool first;
                using (var signal = new EventWaitHandle(false, EventResetMode.AutoReset, OpenEventName))
                using (var mutex = new Mutex(false, MutexName, out first))
                {
                    if (!first)
                    {
                        signal.Set();
                        return 0;
                    }
                    int port;
                    try { port = AvailablePort(Port); }
                    catch (SocketException) { ShowError(Busy); return 3; }
                    using (var server = new LocalServer(port))
                    {
                        server.Start(null);
                        using (var app = new Tray(server, signal)) Application.Run(app);
                    }
                }
                return 0;
            }
            catch (Exception ex)
            {
                if (!smoke) ShowError(ex is InvalidDataException ? ex.Message :
                    "Не удалось запустить «Сверку». Проверьте доступ к папке приложения и повторите установку, если файлы повреждены.");
                return 1;
            }
        }

        internal static void ShowError(string reason)
        {
            MessageBox.Show(reason, AppName, MessageBoxButtons.OK, MessageBoxIcon.Warning);
        }

        static int AvailablePort(int port)
        {
            var listener = new TcpListener(IPAddress.Loopback, port);
            try
            {
                listener.ExclusiveAddressUse = true;
                listener.Start();
                return ((IPEndPoint)listener.LocalEndpoint).Port;
            }
            finally { listener.Stop(); }
        }

        // Для проверки установки создаём отдельное хранилище и не открываем браузер.
        static int Smoke()
        {
            string root = Path.Combine(Path.GetTempPath(), "Sverka-check-" + Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(root);
            try
            {
                using (var server = new LocalServer(AvailablePort(0)))
                {
                    server.Start(Path.Combine(root, "check.sqlite3"));
                    var clock = Stopwatch.StartNew();
                    while (clock.Elapsed.TotalSeconds < 60)
                    {
                        if (server.Exited) return 4;
                        if (server.Ready()) return server.Stop() ? 0 : 6;
                        Thread.Sleep(180);
                    }
                    return 5;
                }
            }
            finally { Directory.Delete(root, true); }
        }
    }

    internal sealed class Tray : ApplicationContext
    {
        readonly LocalServer server;
        readonly EventWaitHandle openSignal;
        readonly System.Windows.Forms.Timer timer = new System.Windows.Forms.Timer();
        readonly NotifyIcon icon = new NotifyIcon();
        readonly Icon image;
        readonly ContextMenuStrip menu = new ContextMenuStrip();
        readonly Stopwatch clock = Stopwatch.StartNew();
        readonly ToolStripItem open;
        bool started;
        bool closing;

        internal Tray(LocalServer server, EventWaitHandle signal)
        {
            this.server = server;
            openSignal = signal;
            image = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            open = menu.Items.Add("Открыть Сверку", null, delegate { Open(); });
            open.Enabled = false;
            menu.Items.Add(new ToolStripSeparator());
            menu.Items.Add("Завершить работу", null, delegate { Close(null); });
            icon.Icon = image ?? SystemIcons.Application;
            icon.Text = "Сверка · запуск";
            icon.ContextMenuStrip = menu;
            icon.DoubleClick += delegate { Open(); };
            icon.Visible = true;
            timer.Interval = 250;
            timer.Tick += Tick;
            timer.Start();
        }

        void Tick(object sender, EventArgs e)
        {
            if (closing) return;
            if (server.Exited)
            {
                Close(started ? "Работа локального сервера прервана. Запустите «Сверку» повторно." :
                    "Сервер не запустился. Проверьте доступ к хранилищу и убедитесь, что другая копия «Сверки» закрыта.");
                return;
            }
            bool requested = openSignal.WaitOne(0);
            if (!started)
            {
                if (server.Ready())
                {
                    started = open.Enabled = true;
                    icon.Text = "Сверка · проверка договоров";
                    Open();
                }
                else if (clock.Elapsed.TotalSeconds >= 60)
                    Close("Сервер не ответил за минуту. Проверьте доступ к папке приложения и повторите запуск.");
            }
            else if (requested) Open();
        }

        void Open()
        {
            if (closing || !started) return;
            if (!server.OwnsPort())
            {
                Close("Не удалось подтвердить адрес локального сервера. Запустите «Сверку» снова.");
                return;
            }
            try { Process.Start(new ProcessStartInfo(server.Url) { UseShellExecute = true }); }
            catch (Exception) { Launcher.ShowError("Откройте в браузере адрес " + server.Url); }
        }

        void Close(string error)
        {
            if (closing) return;
            closing = true;
            timer.Stop();
            icon.Text = "Сверка · завершение работы";
            menu.Enabled = false;
            bool stopped = server.Stop();
            icon.Visible = false;
            if (error != null) Launcher.ShowError(error);
            else if (!stopped) Launcher.ShowError("Сервер не ответил при завершении работы. При следующем входе проверьте последние изменения.");
            ExitThread();
        }

        protected override void Dispose(bool disposing)
        {
            if (disposing)
            {
                timer.Dispose();
                icon.Dispose();
                if (image != null) image.Dispose();
                menu.Dispose();
            }
            base.Dispose(disposing);
        }
    }

    internal sealed class LocalServer : IDisposable
    {
        readonly int port;
        readonly string url;
        readonly SafeFileHandle job = Native.CreateProcessGroup();
        Process python;
        bool stopped;

        internal LocalServer(int port)
        {
            this.port = port;
            url = "http://127.0.0.1:" + port + "/";
        }

        internal string Url { get { return url; } }
        internal bool Exited { get { return python == null || python.HasExited; } }

        internal void Start(string temporaryDatabase)
        {
            string root = Launcher.Root;
            string runtime = Path.Combine(root, "runtime");
            string profile = File.ReadAllText(Path.Combine(root, "profile.txt"), Encoding.UTF8).Trim();
            if (profile != "rules" && profile != "qwen3-1.7b" && profile != "qwen3.5-4b")
                throw new InvalidDataException("Профиль проверки повреждён. Повторите установку и выберите режим проверки.");
            string args = "-I -B -X utf8 desktop.py --no-browser --port " + port;
            if (temporaryDatabase != null) args += " --db \"" + temporaryDatabase + "\"";
            var start = new ProcessStartInfo(Path.Combine(runtime, "python.exe"), args)
            {
                CreateNoWindow = true,
                UseShellExecute = false,
                WorkingDirectory = root,
                WindowStyle = ProcessWindowStyle.Hidden
            };
            // Передаём только параметры, нужные встроенному процессу и его рабочим процессам.
            var variables = start.EnvironmentVariables;
            variables.Clear();
            foreach (string key in new[] { "SystemRoot", "WINDIR", "USERPROFILE", "APPDATA",
                "LOCALAPPDATA", "TEMP", "TMP", "USERNAME", "USERDOMAIN", "NUMBER_OF_PROCESSORS",
                "PROCESSOR_ARCHITECTURE", "PROCESSOR_IDENTIFIER", "PROGRAMDATA" })
            {
                string value = Environment.GetEnvironmentVariable(key);
                if (!String.IsNullOrEmpty(value)) variables[key] = value;
            }
            variables["PATH"] = runtime + ";" + Environment.SystemDirectory + ";" +
                Environment.GetFolderPath(Environment.SpecialFolder.Windows);
            variables["PATHEXT"] = ".EXE;.COM;.BAT;.CMD";
            variables["SVERKA_MODEL"] = profile;
            python = Process.Start(start);
            if (python == null) throw new InvalidOperationException();
            if (!Native.AssignProcessToJobObject(job, python.Handle))
            {
                if (!Exited) python.Kill();
                throw new InvalidOperationException();
            }
        }

        // HTTP-заголовок подтверждает приложение, а PID отличает именно этот запуск.
        internal bool OwnsPort()
        {
            return !Exited && Native.Listens(python.Id, port) && !Exited;
        }

        internal bool Ready()
        {
            if (!OwnsPort()) return false;
            try
            {
                var request = (HttpWebRequest)WebRequest.Create(url + "api/status");
                request.Proxy = null;
                request.Timeout = request.ReadWriteTimeout = 1100;
                request.AllowAutoRedirect = false;
                request.KeepAlive = false;
                using (var response = (HttpWebResponse)request.GetResponse())
                    return response.StatusCode == HttpStatusCode.OK && response.Headers["X-Sverka"] == "1" && OwnsPort();
            }
            catch (WebException ex)
            {
                if (ex.Response != null) ex.Response.Close();
                return false;
            }
        }

        internal bool Stop()
        {
            if (stopped) return true;
            stopped = true;
            if (Exited) return true;
            try
            {
                // Тот же сигнал, что у run.py --stop. Не останавливаем чужой сервер.
                string marker = Path.Combine(Launcher.Root, "instance", "stop-" + port);
                using (File.Open(marker, FileMode.OpenOrCreate, FileAccess.Write, FileShare.ReadWrite)) { }
                return python.WaitForExit(12000) && python.ExitCode == 0;
            }
            catch (IOException) { return false; }
            catch (UnauthorizedAccessException) { return false; }
        }

        public void Dispose()
        {
            try { Stop(); }
            finally
            {
                job.Dispose();
                if (python != null)
                {
                    if (!python.HasExited) python.WaitForExit(3000);
                    python.Dispose();
                }
            }
        }
    }

    internal static class Native
    {
        [StructLayout(LayoutKind.Sequential)]
        struct BasicLimits
        {
            public long ProcessTime, JobTime;
            public uint Flags;
            public UIntPtr MinWorking, MaxWorking;
            public uint ActiveProcesses;
            public UIntPtr Affinity;
            public uint PriorityClass, SchedulingClass;
        }

        [StructLayout(LayoutKind.Sequential)]
        struct ExtendedLimits
        {
            public BasicLimits Basic;
            public ulong ReadOps, WriteOps, OtherOps, ReadBytes, WriteBytes, OtherBytes;
            public UIntPtr ProcessMemory, JobMemory, PeakProcessMemory, PeakJobMemory;
        }

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode)]
        static extern SafeFileHandle CreateJobObject(IntPtr attributes, string name);
        [DllImport("kernel32.dll")]
        static extern bool SetInformationJobObject(SafeFileHandle job, int infoClass,
            ref ExtendedLimits limits, int length);
        [DllImport("kernel32.dll")]
        internal static extern bool AssignProcessToJobObject(SafeFileHandle job, IntPtr process);

        // Закрытие последнего дескриптора завершит Python и Node даже при аварии оболочки.
        internal static SafeFileHandle CreateProcessGroup()
        {
            var job = CreateJobObject(IntPtr.Zero, null);
            var limits = new ExtendedLimits();
            limits.Basic.Flags = 0x2000; // JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if (job.IsInvalid || !SetInformationJobObject(job, 9, ref limits, Marshal.SizeOf(limits)))
            {
                job.Dispose();
                throw new InvalidOperationException();
            }
            return job;
        }

        [DllImport("iphlpapi.dll")]
        static extern uint GetExtendedTcpTable(IntPtr rows, ref int length, bool sorted,
            int family, int tableClass, uint reserved);

        internal static bool Listens(int pid, int port)
        {
            int length = 0;
            // AF_INET, TCP_TABLE_OWNER_PID_LISTENER, ERROR_INSUFFICIENT_BUFFER.
            for (int attempt = 0; attempt < 3; attempt++)
            {
                IntPtr rows = length > 0 ? Marshal.AllocHGlobal(length) : IntPtr.Zero;
                try
                {
                    uint rc = GetExtendedTcpTable(rows, ref length, false, 2, 3, 0);
                    if (rc == 122) continue;
                    if (rc != 0 || rows == IntPtr.Zero) return false;
                    int count = Marshal.ReadInt32(rows);
                    for (int i = 0; i < count; i++)
                    {
                        int offset = 4 + 24 * i; // MIB_TCPROW_OWNER_PID
                        if (Marshal.ReadInt32(rows, offset + 20) != pid ||
                            Marshal.ReadInt32(rows, offset + 4) != 0x0100007f) continue;
                        if (Marshal.ReadByte(rows, offset + 8) * 256 + Marshal.ReadByte(rows, offset + 9) == port)
                            return true;
                    }
                    return false;
                }
                finally { if (rows != IntPtr.Zero) Marshal.FreeHGlobal(rows); }
            }
            return false;
        }
    }
}
