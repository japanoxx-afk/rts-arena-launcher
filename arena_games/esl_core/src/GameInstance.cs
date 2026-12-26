using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;

namespace Esl {
    public sealed class OtherGame {
        public int Pid; public string Name,Path;
        public bool Main { get { return String.Equals(Name+".exe",AppInfo.GameExe,StringComparison.OrdinalIgnoreCase); } }
        public bool Editor { get { return Name.IndexOf("map edit",StringComparison.OrdinalIgnoreCase)>=0; } }
        public string Label { get { return Name+".exe"+(Editor?" (맵 에디터)":""); } }
    }

    // 게임은 시작할 때(0x4637E0) "조선의반격"이라는 이름의 공유 메모리를 만들고, 같은 이름이 이미 있으면 아무 안내 없이 종료 코드 0으로 끝납니다.
    // [HQ]Syw2plus.exe와 맵 에디터(Map edit3.exe)도 같은 이름을 쓰므로, 그중 하나만 켜져 있어도 게임이 "바로 종료"됩니다.
    public static class GameInstance {
        // 게임이 A 함수에 넘기는 바이트 그대로(CP949 "조선의반격"). 시스템 문자 집합이 한국어가 아니어도 게임과 같은 이름이 됩니다.
        static readonly byte[] MappingName={0xC1,0xB6,0xBC,0xB1,0xC0,0xC7,0xB9,0xDD,0xB0,0xDD,0};

        // 지금 게임을 켜면 스스로 끝나는 상태인지.
        public static bool Held() {
            IntPtr h=OpenFileMappingA(6,false,MappingName); // FILE_MAP_READ|FILE_MAP_WRITE
            if(h==IntPtr.Zero)return false;
            CloseHandle(h); return true;
        }

        // 방금 끝난 게임이 정리되는 동안 기다립니다. 그래도 남아 있으면 true.
        public static bool HeldAfter(int milliseconds) {
            var clock=Stopwatch.StartNew();
            while(Held()) { if(clock.ElapsedMilliseconds>=milliseconds)return true; Thread.Sleep(100); }
            return false;
        }

        // 이름이나 창 클래스로 찾은, 살아 있는 같은 계열 프로그램들 (숨은 창도 찾습니다).
        public static List<OtherGame> Others(int except=0) {
            var pids=new HashSet<int>();
            foreach(var p in Process.GetProcesses())using(p)
                try { if(Family(p.ProcessName))pids.Add(p.Id); } catch(InvalidOperationException) {}
            string cls=WindowClass();
            EnumWindows((w,l)=>{
                var name=new StringBuilder(64); GetClassNameW(w,name,64);
                if(name.ToString()==cls) { int pid; GetWindowThreadProcessId(w,out pid); if(pid!=0)pids.Add(pid); }
                return true;
            },IntPtr.Zero);
            pids.Remove(except); pids.Remove(Process.GetCurrentProcess().Id);
            var found=new List<OtherGame>();
            foreach(int pid in pids) {
                if(!GameSession.Alive(pid))continue;
                try { using(var p=Process.GetProcessById(pid))found.Add(new OtherGame{Pid=pid,Name=p.ProcessName,Path=PathOf(pid)}); }
                catch(ArgumentException) {} catch(InvalidOperationException) {}
            }
            return found.OrderBy(g=>g.Pid).ToList();
        }
        public static bool Family(string name) {
            return name.IndexOf("syw2plus",StringComparison.OrdinalIgnoreCase)>=0||name.StartsWith("map edit",StringComparison.OrdinalIgnoreCase);
        }
        public static string Labels(IEnumerable<OtherGame> games) { return String.Join(", ",games.Select(g=>g.Label).Distinct().ToArray()); }

        static string WindowClass() { return Encoding.Default.GetString(MappingName,0,MappingName.Length-1); }
        static string PathOf(int pid) {
            IntPtr h=OpenProcess(0x1000,false,pid); // QUERY_LIMITED_INFORMATION
            if(h==IntPtr.Zero)return "";
            try { var b=new StringBuilder(1024); int n=b.Capacity; return QueryFullProcessImageNameW(h,0,b,ref n)?b.ToString():""; }
            finally { CloseHandle(h); }
        }

        delegate bool EnumProc(IntPtr w,IntPtr l);
        [DllImport("kernel32.dll",SetLastError=true)] static extern IntPtr OpenFileMappingA(uint access,bool inherit,byte[] name);
        [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr h);
        [DllImport("kernel32.dll")] static extern IntPtr OpenProcess(uint access,bool inherit,int pid);
        [DllImport("kernel32.dll",CharSet=CharSet.Unicode)] static extern bool QueryFullProcessImageNameW(IntPtr h,uint flags,StringBuilder name,ref int size);
        [DllImport("user32.dll")] static extern bool EnumWindows(EnumProc f,IntPtr l);
        [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern int GetClassNameW(IntPtr w,StringBuilder s,int n);
        [DllImport("user32.dll")] static extern int GetWindowThreadProcessId(IntPtr w,out int pid);
    }
}
