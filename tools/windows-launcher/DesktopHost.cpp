// 同一个原生进程负责加载项目解释器、运行官方入口和持有 Qt 主窗口。
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <shellapi.h>
#include <filesystem>
#include <fstream>
#include <string>
#include <vector>

namespace fs = std::filesystem;

// RTSS 提供的应用级兼容声明，只影响本 EXE，不改变任何全局或游戏配置。
extern "C" {
    __declspec(dllexport) DWORD RTSSHooksCompatibility = 0;
}

static fs::path interpreterHome(const fs::path& venv) {
    std::ifstream config(venv / L"pyvenv.cfg");
    for (std::string line; std::getline(config, line);) {
        const auto split = line.find('=');
        if (split == std::string::npos) continue;
        auto key = line.substr(0, split);
        key.erase(key.find_last_not_of(" \t") + 1);
        if (key != "home") continue;
        const auto first = line.find_first_not_of(" \t", split + 1);
        if (first == std::string::npos) return {};
        const auto last = line.find_last_not_of(" \t\r");
        return fs::u8path(line.substr(first, last - first + 1));
    }
    return {};
}

// 取基础解释器的真实版本，兼容标准 venv 和 uv 生成的不同配置字段。
static fs::path pythonLibrary(const fs::path& home) {
    const auto executable = home / L"pythonw.exe";
    const auto size = GetFileVersionInfoSizeW(executable.c_str(), nullptr);
    if (!size) return {};
    std::vector<BYTE> data(size);
    if (!GetFileVersionInfoW(executable.c_str(), 0, size, data.data())) return {};
    VS_FIXEDFILEINFO* version = nullptr;
    UINT bytes = 0;
    if (!VerQueryValueW(data.data(), L"\\", reinterpret_cast<void**>(&version), &bytes)
        || bytes < sizeof(*version) || version->dwSignature != VS_FFI_SIGNATURE) return {};
    const auto major = HIWORD(version->dwFileVersionMS);
    const auto minor = LOWORD(version->dwFileVersionMS);
    if (major != 3 || minor < 11) return {};
    return home / (L"python3" + std::to_wstring(minor) + L".dll");
}

static const wchar_t checks[] = LR"py(
import os, sys
from pathlib import Path
root = Path.cwd()
venv = root / '.venv'
assert Path(sys.executable) == venv / 'Scripts/pythonw.exe'
assert Path(sys.prefix) == venv and Path(sys._base_executable) == Path(sys.base_prefix) / 'pythonw.exe'
assert sys.flags.isolated and sys.dont_write_bytecode
sys.path.insert(0, str(root))
from app.core.config import ConfigManager
config = ConfigManager.load(project_root=root)
if '--database' in sys.argv:
    sys.stdout.buffer.write(str(config.db_path).encode('utf-8'))
elif '--launch-info' in sys.argv:
    # 复用桌面端的同一套读取规则，避免在启动页显示前导入整个服务桥。
    import runpy
    module = root / 'app/desktop/night_preferences.py'
    skip = module.is_file() and runpy.run_path(str(module))['read_preferences'](config.data_dir)['skip_splash']
    sys.stdout.buffer.write((('1' if skip else '0') + '\n' + str(config.db_path)).encode('utf-8'))
else:
    from app.cli import desktop_main
    from app.desktop.main_window import ProjectMemoryMainWindow
    if '--classic' not in sys.argv:
        from app.desktop.workbench import BUNDLE
        from PySide6.QtCore import QResource, QFile
        assert Path(os.environ['QTWEBENGINEPROCESS_PATH']).is_file()
        assert QResource.registerResource(str(BUNDLE))
        assert QFile.exists(':/workbench/index.html') and QFile.exists(':/workbench/porcelain.js')
)py";

// 宿主保留一个只含进程号的本会话映射。即使用户关闭等待页或转到经典版，
// 再次双击时也能找到尚未创建窗口的同库进程，避免启动第二份工作台。
static int registerInstance() {
    wchar_t token[33]{};
    const auto count = GetEnvironmentVariableW(L"PMOS_LAUNCH_INSTANCE", token, 33);
    if (!count) return 0;
    if (count != 32 || wcsspn(token, L"0123456789ABCDEF") != 32) return 3;
    _wputenv_s(L"PMOS_LAUNCH_INSTANCE", L"");
    const auto name = std::wstring(L"Local\\ProjectMemoryOS.SourceLauncher.") + token + L".Host";
    // 句柄不继承，仅在宿主进程运行期间持有，进程退出时随之释放。
    const auto mapping = CreateFileMappingW(INVALID_HANDLE_VALUE, nullptr, PAGE_READWRITE,
                                             0, sizeof(DWORD), name.c_str());
    if (!mapping) return 3;
    if (GetLastError() == ERROR_ALREADY_EXISTS) return 6;
    auto* pid = static_cast<DWORD*>(MapViewOfFile(mapping, FILE_MAP_WRITE, 0, 0, sizeof(DWORD)));
    if (!pid) return 3;
    *pid = GetCurrentProcessId();
    UnmapViewOfFile(pid);
    return 0;
}

static int run(int argc, wchar_t** argv) {
    std::wstring filename(32768, L'\0');
    const auto used = GetModuleFileNameW(nullptr, filename.data(), static_cast<DWORD>(filename.size()));
    if (!used || used == filename.size()) return 2;
    filename.resize(used);
    const auto root = fs::path(filename).parent_path();
    if (!SetCurrentDirectoryW(root.c_str())) return 2;
    if (argc == 1) {
        // 误双击宿主时仍走启动页、同库复用和最大化流程。
        const auto launcher = root / L"ProjectMemoryOS.exe";
        return reinterpret_cast<INT_PTR>(ShellExecuteW(nullptr, L"open", launcher.c_str(),
            nullptr, root.c_str(), SW_SHOWNORMAL)) > 32 ? 0 : 2;
    }
    const std::wstring mode = argv[1];
    const bool classic = argc == 3 && wcscmp(argv[2], L"--classic") == 0;
    if ((argc != 2 && !classic) ||
        (mode != L"--desktop" && mode != L"--self-test" && mode != L"--database"
            && mode != L"--launch-info")) return 64;
    if (mode == L"--desktop") {
        const auto status = registerInstance();
        if (status) return status;
    }

    const auto venv = root / L".venv";
    const auto python = venv / L"Scripts/pythonw.exe";
    const auto home = interpreterHome(venv);
    if (!home.is_absolute() || !fs::is_regular_file(python)) return 2;
    const auto library = pythonLibrary(home);
    const auto qt = venv / L"Lib/site-packages/PySide6";
    if (library.empty() || !fs::is_regular_file(library) || !fs::is_directory(qt)) return 2;
    // 仅本进程生效。基础目录来自 pyvenv.cfg，排除工作目录和 PATH 中的同名 DLL。
    if (!SetDefaultDllDirectories(LOAD_LIBRARY_SEARCH_SYSTEM32 | LOAD_LIBRARY_SEARCH_USER_DIRS)
        || !AddDllDirectory(home.c_str()) || !AddDllDirectory((home / L"DLLs").c_str())
        || !AddDllDirectory(qt.c_str())) return 3;
    if (_wputenv_s(L"__PYVENV_LAUNCHER__", L"") || _wputenv_s(L"VIRTUAL_ENV", venv.c_str())
        || _wputenv_s(L"PMOS_PROJECT_ROOT", root.c_str())
        || _wputenv_s(L"QTWEBENGINEPROCESS_PATH", (qt / L"QtWebEngineProcess.exe").c_str())) return 3;
    const auto dll = LoadLibraryExW(library.c_str(), nullptr,
        LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_SYSTEM32);
    if (!dll) return 3;
    using PythonMain = int (__cdecl*)(int, wchar_t**);
    const auto symbol = GetProcAddress(dll, "Py_Main");
    if (!symbol) return 3;
    PythonMain mainFunc;
    static_assert(sizeof(mainFunc) == sizeof(symbol));
    memcpy(&mainFunc, &symbol, sizeof(mainFunc));

    // 把虚拟环境的绝对解释器路径作为 argv[0]，确保 site、sys.executable 和子进程一致。
    std::vector<std::wstring> args{python.wstring(), L"-I", L"-B"};
    if (mode == L"--desktop") {
        args.emplace_back((root / L"scripts/run_desktop.py").wstring());
        args.emplace_back(L"--no-console");
    } else {
        args.emplace_back(L"-c");
        args.emplace_back(checks);
        args.emplace_back(mode);
    }
    if (classic) args.emplace_back(L"--classic");
    std::vector<wchar_t*> pointers;
    for (auto& arg : args) pointers.push_back(arg.data());
    pointers.push_back(nullptr);
    return mainFunc(static_cast<int>(args.size()), pointers.data());
}

int WINAPI wWinMain(HINSTANCE, HINSTANCE, PWSTR, int) {
    try {
        return run(__argc, __wargv);
    } catch (const std::exception&) {
        return 3;
    }
}
