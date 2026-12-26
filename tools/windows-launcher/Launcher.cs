using System;
using System.Diagnostics;
using System.IO;
using System.IO.MemoryMappedFiles;
using System.Management;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Windows.Forms;

[assembly: AssemblyTitle("记忆工坊 · Project Memory OS")]
[assembly: AssemblyProduct("Project Memory OS")]
[assembly: AssemblyDescription("记忆工坊桌面启动器")]
[assembly: AssemblyVersion("3.0.0.0")]
[assembly: AssemblyFileVersion("3.0.0.0")]
[assembly: AssemblyInformationalVersion("3.0.0")]

internal static class Launcher {
    static readonly string Root = AppDomain.CurrentDomain.BaseDirectory;
    static readonly string Host = Path.Combine(Root, "ProjectMemoryOS.Desktop.exe");
    static readonly string Python = Path.Combine(Root, @".venv\Scripts\pythonw.exe");
    static readonly string Entry = Path.Combine(Root, @"scripts\run_desktop.py");
    const string Brand = "记忆工坊 · Project Memory OS";
    const string Marker = "ProjectMemoryOS.SourceLauncher";
    const string Ready = "ProjectMemoryOS.FirstFrameReady";
    const int Restart = -1;
    static bool classic, quiet, test, noSplash, skipOpening;
    static string tag, database;
    delegate bool WindowCallback(IntPtr window, IntPtr data);
    [DllImport("user32.dll")] static extern bool EnumWindows(WindowCallback callback, IntPtr data);
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr window);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern int GetWindowText(IntPtr hwnd, StringBuilder buffer, int count);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr hwnd, out int pid);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern IntPtr GetProp(IntPtr hwnd, string name);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern bool SetProp(IntPtr hwnd, string name, IntPtr data);
    [DllImport("user32.dll")] static extern bool IsIconic(IntPtr hwnd);
    [DllImport("user32.dll")] static extern bool ShowWindowAsync(IntPtr hwnd, int cmd);
    [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr hwnd);
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern uint RegisterWindowMessage(string name);
    [DllImport("user32.dll")] static extern bool PostMessage(IntPtr hwnd, uint message, IntPtr wParam, IntPtr lParam);

    // 由原项目解析数据库位置，兼容配置文件、相对路径及各项环境变量的覆盖优先级。
    static string DatabasePath() {
        var info = HostInfo("--launch-info");
        info.RedirectStandardOutput = true;
        info.StandardOutputEncoding = Encoding.UTF8;
        using (var probe = Process.Start(info)) {
            var output = probe.StandardOutput.ReadToEndAsync();
            if (!probe.WaitForExit(12000) || probe.ExitCode != 0 || !output.Wait(1000)) return null;
            string[] lines = output.Result.Split(new[] {'\n'},2);
            if (lines.Length != 2) return null;
            skipOpening = noSplash || lines[0].Trim() == "1";
            string path = lines[1].Trim();
            return Path.IsPathRooted(path) ? path : null;
        }
    }

    // 数据目录或界面不同的实例必须相互独立，允许用户在两个界面之间切换。
    static string InstanceTag() {
        string value = Root + "|" + (classic ? "classic" : "workbench") + "|" + database;
        using (var hash = SHA256.Create()) {
            return Marker + "." + BitConverter.ToString(hash.ComputeHash(
                Encoding.UTF8.GetBytes(value.ToUpperInvariant())), 0, 16).Replace("-", "");
        }
    }

    // 新窗口直接由原生宿主持有。兼容用户手工运行的 Python 入口和旧版已打开的窗口。
    static bool OwnsWindow(int pid, int child) {
        if (child != 0) return pid == child;
        try {
            using (var proc = Process.GetProcessById(pid)) {
                string name = proc.ProcessName.ToLowerInvariant();
                if (name == "projectmemoryos.desktop")
                    return String.Equals(proc.MainModule.FileName, Host, StringComparison.OrdinalIgnoreCase)
                        && DatabaseUsers.Uses(database,pid);
                if (name != "python" && name != "pythonw") return false;
            }
            using (var wmi = new ManagementObject("Win32_Process.Handle='" + pid + "'")) {
                wmi.Get();
                int parent = Convert.ToInt32(wmi["ParentProcessId"]);
                string line = ((string)wmi["CommandLine"] ?? "").Replace('/', '\\');
                if (line.IndexOf(Entry, StringComparison.OrdinalIgnoreCase) >= 0) return DatabaseUsers.Uses(database,pid);
                if (line.IndexOf(@"scripts\run_desktop.py", StringComparison.OrdinalIgnoreCase) < 0) return false;
                using (var wrapper = Process.GetProcessById(parent)) {
                    string src = wrapper.MainModule.FileName;
                    return (String.Equals(src, Python, StringComparison.OrdinalIgnoreCase)
                        || String.Equals(src, Path.Combine(Root, @".venv\Scripts\python.exe"), StringComparison.OrdinalIgnoreCase))
                        && DatabaseUsers.Uses(database,pid);
                }
            }
        } catch (Exception) {
            // WMI 暂不可用时，已标记的窗口仍然可以通过实例标记识别。
            return false;
        }
    }

    static IntPtr Find(int child, out IntPtr failed) {
        IntPtr found = IntPtr.Zero, problem = IntPtr.Zero, fallback = IntPtr.Zero;
        EnumWindows(delegate(IntPtr h, IntPtr unused) {
            if (!IsWindowVisible(h)) return true;
            if (child == 0 && GetProp(h, tag) != IntPtr.Zero) { found = h; return false; }
            if (child == 0 && GetProp(h, Marker) != IntPtr.Zero) return true;
            var b = new StringBuilder(200);
            if (GetWindowText(h,b,b.Capacity) == 0) return true;
            string title = b.ToString();
            bool legacy = title.StartsWith("Project Memory OS v", StringComparison.Ordinal)
                       && title.EndsWith("个人记忆与认知操作系统", StringComparison.Ordinal);
            // 官方入口在 WebEngine 初始化失败时可能自行回退到经典端。
            if (title != Brand && !legacy) return true;
            if (child == 0 && classic != legacy) return true;
            int pid;
            GetWindowThreadProcessId(h, out pid);
            if (!OwnsWindow(pid,child)) return true;
            if (child != 0 && legacy && !classic) {
                // 从新版菜单打开的经典窗口也可能属于同一 PID，优先唤回真正的工作台。
                fallback = h;
                return true;
            }
            if (child != 0 && !legacy) {
                // Qt 的外壳先于网页出现，必须等首帧可操作信号，不能凭窗口标题退场。
                var state = GetProp(h,Ready);
                if (state == new IntPtr(2)) problem = h;
                if (state != new IntPtr(1)) return true;
            }
            found = h;
            return false;
        },IntPtr.Zero);
        failed = problem;
        return found != IntPtr.Zero ? found : fallback;
    }

    static void Activate(IntPtr window) {
        if (SetProp(window,tag,new IntPtr(1))) SetProp(window,Marker,new IntPtr(1));
        if (IsIconic(window)) ShowWindowAsync(window, 9);
        ShowWindowAsync(window, 3);
        SetForegroundWindow(window);
    }

    static int Report(int code, string message) {
        if (!quiet) MessageBox.Show(message,Brand,MessageBoxButtons.OK,
                     code == 0 ? MessageBoxIcon.Information : MessageBoxIcon.Warning);
        return code;
    }

    static ProcessStartInfo HostInfo(string args) {
        string program = Host;
#if PMOS_FROZEN
        // 冻结版由控制台入口返回启动偏好，GUI 宿主不依赖标准输出。
        if (args == "--launch-info") program = Path.Combine(Root, "pmos.exe");
#endif
        var start = new ProcessStartInfo(program, args + (classic ? " --classic" : "")) {
            WorkingDirectory=Root, UseShellExecute=false, CreateNoWindow=true
        };
#if !PMOS_FROZEN
        start.EnvironmentVariables["PMOS_PROJECT_ROOT"] = Root;
#endif
        if (args == "--desktop") {
            start.EnvironmentVariables["PMOS_LAUNCH_INSTANCE"] = tag.Substring(Marker.Length + 1);
            start.EnvironmentVariables["PMOS_LAUNCH_MANAGED"] = "1";
        }
        return start;
    }
    static Process Start(string args) {
        return Process.Start(HostInfo(args));
    }

    static int Probe() {
        // 离屏绘制启动页，检查内嵌资源。随后仅导入依赖并解析配置，不实例化业务运行时。
        try {
            using (var preview = Splash.Render(640,360,classic)) { }
        } catch (Exception) {
            return Report(3,"无法绘制启动页。请检查启动器文件是否完整，或用 --no-splash 跳过启动页。");
        }
        using (var probe = Start("--self-test")) {
            if (!probe.WaitForExit(30000)) return Report(5,"自检超时。请检查应用目录和运行环境。");
            if (probe.ExitCode != 0)
                return Report(3,"未能加载桌面组件、配置或离线资源。\n请检查程序文件和配置是否完整。");
            return Report(0,(classic ? "经典界面" : "记忆工坊") +
                "自检通过。\n已确认启动页、桌面宿主、配置和界面依赖可用。未打开数据库。");
        }
    }

    static string Missing() {
        if (!File.Exists(Host)) return "缺少 ProjectMemoryOS.Desktop.exe。\n请将两个 EXE 一起放在项目根目录。";
#if PMOS_FROZEN
        if (!File.Exists(Path.Combine(Root,"pmos.exe")) || !Directory.Exists(Path.Combine(Root,"_internal")))
            return "程序文件不完整。请重新安装或完整解压便携包。";
        if (!classic && !File.Exists(Path.Combine(Root,@"_internal\app\desktop\resources\workbench.rcc")))
            return "缺少工作台离线资源。请重新安装或完整解压便携包。";
#else
        if (!File.Exists(Python) || !File.Exists(Entry) || !File.Exists(Path.Combine(Root,@"app\cli.py"))
            || !File.Exists(Path.Combine(Root,@".venv\pyvenv.cfg")))
            return "项目入口或虚拟环境不完整。\n请检查 scripts\\install.ps1 的安装结果。";
        if (!classic && !File.Exists(Path.Combine(Root,@"app\desktop\resources\workbench.rcc")))
            return "缺少工作台离线资源 workbench.rcc。\n可以先打开经典版。";
#endif
        return null;
    }

    static Process ExistingHost() {
        try {
            using (var map = MemoryMappedFile.OpenExisting(@"Local\" + tag + ".Host",MemoryMappedFileRights.Read))
            using (var view = map.CreateViewAccessor(0,4,MemoryMappedFileAccess.Read)) {
                int id = view.ReadInt32(0);
                if (id <= 0) throw new InvalidDataException();
                var app = Process.GetProcessById(id);
                try {
                    if (!app.HasExited && String.Equals(app.MainModule.FileName,Host,StringComparison.OrdinalIgnoreCase))
                        return app;
                } catch {
                    app.Dispose();
                    throw;
                }
                app.Dispose();
                throw new InvalidDataException();
            }
        } catch (FileNotFoundException) { return null; }
        catch (ArgumentException) { return null; } // 读取与进程退出恰好同时发生。
    }

    // 只在启动器或同一启动请求的主窗口处于前台时盖住尚未渲染的 Qt 外壳。
    static void FollowForeground(Splash splash, int appId) {
        IntPtr foreground = GetForegroundWindow();
        if (foreground == IntPtr.Zero) return;
        int owner;
        GetWindowThreadProcessId(foreground,out owner);
        bool front = foreground == splash.Handle || (appId > 0 && owner == appId);
        if (splash.TopMost != front) splash.TopMost = front;
        if (front && foreground != splash.Handle) splash.Activate();
    }

    static void Show(Splash splash) {
        if (!splash.Visible) {
            splash.Show();
            if (!String.IsNullOrEmpty(tag)) SetProp(splash.Handle,tag+".Splash",new IntPtr(1));
        }
    }

    static int ToClassic() {
        var info = new ProcessStartInfo(Assembly.GetExecutingAssembly().Location,
            "--classic --no-splash" + (quiet ? " --quiet" : "")) {
            WorkingDirectory=Root, UseShellExecute=false, CreateNoWindow=true
        };
        // 经典版也走自身的按库复用逻辑，不强制结束仍在加载的工作台。
        using (var other = Process.Start(info)) { return 0; }
    }

    // 诊断沿用 --self-test，只检查运行条件。避免在失败途中另开业务运行时或读写数据库。
    static LaunchChoice Failure(Splash splash, string reason, int appId) {
        splash.Failure(reason,false);
        Show(splash);
        Process probe = null;
        var timer = new Stopwatch();
        string diagnosis = null;
        try {
            for (;;) {
                Application.DoEvents();
                FollowForeground(splash,appId);
                var choice = splash.TakeChoice();
                if (choice == LaunchChoice.Diagnostics) {
                    if (splash.Diagnosing) {
                        splash.Failure(reason,false);
                    } else {
                        if (diagnosis == null && probe == null) {
                            diagnosis = Missing();
                            if (diagnosis == null) {
                                try {
                                    probe = Start("--self-test");
                                    timer.Restart();
                                } catch (Exception) {
                                    diagnosis = "无法运行启动自检。\n请核对本机安装和文件权限。";
                                }
                            }
                        }
                        splash.Failure(diagnosis ?? "正在检查宿主、配置和界面依赖…\n本次自检不打开数据库。",true);
                    }
                } else if (choice != LaunchChoice.None) return choice;
                if (probe != null && diagnosis == null && (probe.HasExited || timer.ElapsedMilliseconds >= 30000)) {
                    diagnosis = !probe.HasExited ? "启动自检超时，尚未取得结果。"
                        : probe.ExitCode == 0 ? "宿主、配置和界面依赖自检通过。\n未检查数据库完整性。"
                        : "启动自检未通过（退出码 " + probe.ExitCode + "）。\n请检查虚拟环境、配置和离线资源。";
                    if (splash.Diagnosing) splash.Failure(diagnosis,true);
                }
                Thread.Sleep(32);
            }
        } finally {
            if (probe != null) probe.Dispose();
        }
    }

    static int Decide(LaunchChoice choice, int code) {
        if (choice == LaunchChoice.Classic) return ToClassic();
        return choice == LaunchChoice.Retry ? Restart : code;
    }

    static int BootError(int code, string reason) {
        if (test || quiet) return Report(code,reason);
        using (var splash = new Splash(classic)) return Decide(Failure(splash,reason,0),code);
    }

    static int WaitForWindow(Process app) {
        var clock = Stopwatch.StartNew();
        Splash splash = null;
        try {
            for (;;) {
                IntPtr problem = IntPtr.Zero;
                IntPtr window = app.HasExited ? IntPtr.Zero : Find(app.Id,out problem);
                if (window != IntPtr.Zero) {
                    if (splash != null) splash.Hide();
                    Activate(window);
                    return 0;
                }
                long elapsed = clock.ElapsedMilliseconds;
                bool ended = app.HasExited;
                if (ended || problem != IntPtr.Zero || elapsed >= 20000) {
                    int code = ended || problem != IntPtr.Zero ? 4 : 5;
                    if (quiet) return code;
                    if (splash == null) splash = new Splash(classic);
                    string reason = ended ? "启动进程已退出（退出码 " + app.ExitCode + "）。"
                        : problem != IntPtr.Zero ? "工作台报告首帧加载失败。"
                        : "20 秒内未能完成启动。重试会先检查原进程。";
                    var choice = Failure(splash,reason + "\n数据状态尚未确认。",app.Id);
                    if (choice != LaunchChoice.Retry || app.HasExited) return Decide(choice,code);
                    // 只有首帧明确报错才向本次请求的同一窗口发送刷新请求。慢启动只续等。
                    if (problem != IntPtr.Zero && GetProp(problem,Ready) == new IntPtr(2)) {
                        int owner;
                        GetWindowThreadProcessId(problem,out owner);
                        uint reload = RegisterWindowMessage("ProjectMemoryOS.RetryFirstFrame");
                        if (owner == app.Id && reload != 0) PostMessage(problem,reload,IntPtr.Zero,IntPtr.Zero);
                    }
                    clock.Restart();
                    if (skipOpening) splash.Hide();
                    else splash.Waiting(0);
                    // 给窗口一次消息泵机会处理刷新；不延长任何正常启动的显示时间。
                    if (problem != IntPtr.Zero) {
                        while (clock.ElapsedMilliseconds < 500 && !app.HasExited
                            && GetProp(problem,Ready) == new IntPtr(2)) {
                            Application.DoEvents();
                            Thread.Sleep(16);
                        }
                    }
                    continue;
                }
                if (!skipOpening) {
                    if (splash == null) splash = new Splash(classic);
                    Show(splash);
                    splash.Waiting(elapsed);
                    Application.DoEvents();
                    FollowForeground(splash,app.Id);
                    var choice = splash.TakeChoice();
                    if (choice == LaunchChoice.Classic) return ToClassic();
                    if (choice == LaunchChoice.Close) return 0;
                }
                Thread.Sleep(25);
            }
        } finally { if (splash != null) splash.Dispose(); }
    }

    static int Open() {
        database = DatabasePath();
        if (database == null) return BootError(3,"无法读取本地数据目录。\n请检查数据目录权限和项目配置。");
        tag = InstanceTag();
        using (var gate = new Mutex(false, @"Local\" + tag)) {
            try {
                if (!gate.WaitOne(0)) {
                    EnumWindows(delegate(IntPtr h, IntPtr unused) {
                        if (GetProp(h,tag+".Splash") == IntPtr.Zero || !IsWindowVisible(h)) return true;
                        SetForegroundWindow(h);
                        return false;
                    },IntPtr.Zero);
                    return 0;
                }
            } catch (AbandonedMutexException) { }
            try {
                using (var existing = ExistingHost()) {
                    if (existing != null) return WaitForWindow(existing);
                }
                IntPtr unused;
                IntPtr previous = Find(0,out unused);
                if (previous != IntPtr.Zero) {
                    Activate(previous);
                    return 0;
                }
                using (var app = Start("--desktop")) return WaitForWindow(app);
            } finally { gate.ReleaseMutex(); }
        }
    }

    [STAThread]
    static int Main(string[] args) {
        quiet = Array.IndexOf(args,"--quiet") >= 0;
        foreach (string arg in args) {
            switch (arg) {
                case "--self-test": test=true; break;
                case "--classic": classic=true; break;
                case "--quiet": break;
                case "--no-splash": noSplash=true; break;
                default: return Report(64,"支持的参数为 --classic、--no-splash、--self-test 和 --quiet。");
            }
        }
        for (;;) {
            int result;
            try {
                tag = null;
                string issue = Missing();
                result = issue != null ? BootError(2,issue) : test ? Probe() : Open();
            } catch (Exception e) {
                result = BootError(4,"无法启动记忆工坊，请检查运行环境。\n错误类型 " + e.GetType().Name);
            }
            if (result != Restart) return result;
        }
    }
}
