using System;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;

// 只读查询指定数据库当前由哪些进程使用，不打开 SQLite、不读取进程环境、不请求关闭程序。
internal static class DatabaseUsers {
    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    struct Info {
        public uint Pid;
        public System.Runtime.InteropServices.ComTypes.FILETIME Start;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 256)] public string App;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 64)] public string Service;
        public uint Kind, Status, Session;
        public int Restartable;
    }
    [DllImport("rstrtmgr.dll", CharSet=CharSet.Unicode)]
    static extern int RmStartSession(out uint session, uint flags, StringBuilder key);
    [DllImport("rstrtmgr.dll", CharSet=CharSet.Unicode)]
    static extern int RmRegisterResources(uint session, uint count, string[] paths, uint apps,
                                          IntPtr processes, uint services, IntPtr names);
    [DllImport("rstrtmgr.dll", CharSet=CharSet.Unicode)]
    static extern int RmGetList(uint session, out uint needed, ref uint count, [In, Out] Info[] results, out uint reasons);
    [DllImport("rstrtmgr.dll")] static extern int RmEndSession(uint session);

    internal static bool Uses(string path, int pid) {
        if (!File.Exists(path)) return false;
        uint session;
        if (RmStartSession(out session, 0, new StringBuilder(33)) != 0) return false;
        try {
            if (RmRegisterResources(session,1,new[] {path},0,IntPtr.Zero,0,IntPtr.Zero) != 0) return false;
            uint needed, reasons, count = 16;
            var rows = new Info[count];
            int status = RmGetList(session,out needed,ref count,rows,out reasons);
            if (status == 234 && needed <= 1024) {
                count = needed;
                rows = new Info[count];
                status = RmGetList(session,out needed,ref count,rows,out reasons);
            }
            if (status != 0) return false;
            for (int i = 0; i < count; i++) if (rows[i].Pid == pid) return true;
            return false;
        } finally { RmEndSession(session); }
    }
}
