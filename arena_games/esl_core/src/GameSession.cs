using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Threading;

namespace Esl {
    // 게임을 실행하고 메뉴 확장 DLL(native/esl_menu.c)을 주입합니다. 게임 파일은 바꾸지 않습니다.
    public sealed class GameSession : IDisposable {
        public Process Process { get; private set; }
        public LaunchTrace Trace { get; private set; }
        IntPtr game; // 종료 코드를 읽을 핸들
        public event Action OpenReplaysRequested;
        public event Action Exited;
        readonly ManualResetEvent stop=new ManualResetEvent(false);
        int ended;
        public bool Running { get { return Process!=null&&ended==0&&!Process.HasExited; } }

        // 게임이 끝났는데도 스레드가 하나도 없는 껍데기가 프로세스 목록에 남는 일이 있습니다(드라이버 등이 붙잡고 있을 때).
        // 이런 프로세스는 HasExited가 false이고 강제 종료도 되지 않으므로, 스레드가 있을 때만 실행 중으로 봅니다.
        public static bool Alive(int pid) {
            try { using(var p=Process.GetProcessById(pid))return p.Threads.Count>0; }
            catch(ArgumentException) { return false; } catch(InvalidOperationException) { return false; }
        }
        void End() { if(Interlocked.Exchange(ref ended,1)!=0)return; stop.Set(); var e=Exited; if(e!=null)e(); }
        void Watch() { int pid=Process.Id; while(!stop.WaitOne(3000))if(!Alive(pid)) { Log.Write("게임 종료 확인 pid="+pid); End(); } }

        public static string ExtractHookDll() {
            byte[] bytes;
            using(var s=typeof(GameSession).Assembly.GetManifestResourceStream("Esl.MenuHook")) {
                if(s==null)throw new IOException("런처에 메뉴 확장 DLL이 없습니다.");
                bytes=new byte[s.Length]; s.Read(bytes,0,bytes.Length);
            }
            string hash;
            using(var sha=SHA256.Create())hash=BitConverter.ToString(sha.ComputeHash(bytes)).Replace("-","").Substring(0,12).ToLowerInvariant();
            string dir=Path.Combine(AppInfo.DataDirectory,"bin"); Directory.CreateDirectory(dir);
            string path=Path.Combine(dir,"esl_menu-"+hash+".dll");
            if(!File.Exists(path)) { string tmp=path+".tmp"; File.WriteAllBytes(tmp,bytes); File.Move(tmp,path); }
            return path;
        }

        // record: 전투를 자동으로 녹화합니다. playReplay: 시작하자마자 이 리플레이를 재생합니다.
        // skipIntro: 시작 영상(HQ팀 로고)을 건너뛰고 바로 메인 메뉴로 갑니다.
        public void Start(string gameFolder,bool record,string playReplay,Settings settings) {
            bool skipIntro=settings.SkipIntro,wide=settings.WideScreen;
            string dll=ExtractHookDll();
            string exe=Path.Combine(gameFolder,AppInfo.GameExe);
            var trace=Trace=new LaunchTrace{GameFolder=gameFolder,HeldBefore=GameInstance.Held(),OthersBefore=GameInstance.Others()};
            // 런처 파일에 걸린 호환성 설정은 이 변수로 게임에도 이어져, 직접 실행할 때와 다르게 동작하게 합니다.
            trace.CompatLayer=Environment.GetEnvironmentVariable("__COMPAT_LAYER");
            Environment.SetEnvironmentVariable("__COMPAT_LAYER",null);
            // 아래 값은 주입된 DLL(native/esl_replay.c)이 읽습니다. 게임은 런처의 환경 변수를 물려받습니다.
            Environment.SetEnvironmentVariable("ESL_REPLAY_RECORD",record?"1":"0");
            Environment.SetEnvironmentVariable("ESL_REPLAY_DIR",ReplayLibrary.UserFolder);
            Environment.SetEnvironmentVariable("ESL_LAUNCHER_VERSION",AppInfo.Version);
            string sha=null;
            try { sha=ReplayFile.Sha256(exe); } catch(Exception ex) { Log.Write("게임 해시 계산 실패: "+ex.Message); }
            Environment.SetEnvironmentVariable("ESL_GAME_SHA256",sha);
            Environment.SetEnvironmentVariable("ESL_REPLAY_PLAY",playReplay);
            Directory.CreateDirectory(ReplayLibrary.UserFolder);
            if(wide||settings.Windowed)WideScreen.PrepareDxWnd(gameFolder);
            WindowMode.Apply(gameFolder,settings);
            // 게임 중 Alt+Enter로 전체 화면에서 창으로 바꿀 때 쓸 창 크기 (native/esl_window.c)
            var size=WindowMode.ClientSize(settings);
            Environment.SetEnvironmentVariable("ESL_WINDOW_SIZE",size.Width+"x"+size.Height);
            Environment.SetEnvironmentVariable("ESL_WINDOW_LOCK",settings.LockMouse?"1":"0");
            Process=Launch(exe,gameFolder,skipIntro,wide,out game);
            trace.Pid=Process.Id;
            Process.EnableRaisingEvents=true;
            Process.Exited+=delegate { End(); };
            new Thread(Watch){IsBackground=true,Name="ESL game watch"}.Start();
            Log.Write("게임 실행 pid="+Process.Id);
            WaitForLoader();
            WaitForTitle();
            Inject(Process,dll);
            new Thread(Listen){IsBackground=true,Name="ESL replay button"}.Start();
        }

        // 실행 파일이 정적으로 불러오는 [ESL]Syw2plus.dll이 보이면 로더 초기화가 끝난 것입니다.
        void WaitForLoader() {
            var p=Process; var clock=Stopwatch.StartNew();
            while(clock.ElapsedMilliseconds<15000) {
                if(p.HasExited)throw ExitedEarly();
                if(ReadModules(p)) { Trace.LoaderMs=Trace.Now; return; }
                Thread.Sleep(30);
            }
            Log.Write("ESL DLL 로드를 확인하지 못해 그대로 주입합니다.");
        }

        // 게임이 불러온 모듈을 적어 둡니다(끼어든 프로그램을 알아보려고). ESL DLL이 보이면 true.
        bool ReadModules(Process p) {
            try {
                p.Refresh(); var list=new List<string>(); bool esl=false;
                foreach(ProcessModule m in p.Modules) {
                    list.Add(m.FileName);
                    if(String.Equals(m.ModuleName,"[ESL]Syw2plus.dll",StringComparison.OrdinalIgnoreCase))esl=true;
                }
                if(list.Count>=Trace.Modules.Count)Trace.Modules=list;
                return esl;
            } catch(Win32Exception) {} catch(InvalidOperationException) {}
            return false;
        }

        GameExitedException ExitedEarly() {
            uint code; Trace.Exited(game!=IntPtr.Zero&&GetExitCodeProcess(game,out code)?(uint?)code:null);
            Log.Write("게임이 시작 중에 종료됨\n"+Trace.Text().TrimEnd());
            return new GameExitedException(Trace);
        }

        // 게임을 멈춘 상태로 만든 뒤, 인트로를 건너뛸 때는 영상을 여는 호출 두 곳을 지우고 실행을 재개합니다.
        //   0x424790 (상태 0x28) call 0x4C9830 : HQ팀 로고 영상
        //   0x424760 (상태 0xB4) call 0x4CE8B0 : 오프닝 영상
        // 영상이 열리지 않으면 재생 상태(0x32, 0xBE)가 곧바로 다음 단계로 넘어가 메인 메뉴가 뜹니다. 게임 파일은 바꾸지 않습니다.
        static readonly int[] IntroSites={0x424790,0x424760};
        static readonly byte[][] IntroCalls={new byte[]{0xE8,0x9B,0x50,0x0A,0x00},new byte[]{0xE8,0x4B,0xA1,0x0A,0x00}};
        static readonly byte[] Nop5={0x0F,0x1F,0x44,0x00,0x00};
        static Process Launch(string exe,string folder,bool skipIntro,bool wide,out IntPtr handle) {
            handle=IntPtr.Zero; Process p=null;
            var si=new STARTUPINFO(); si.cb=Marshal.SizeOf(typeof(STARTUPINFO));
            PROCESS_INFORMATION pi;
            // 명령줄을 비우면 경로가 따옴표 없이 넘어가, 공백이 있는 폴더에서는 경로 뒷부분이 게임의 실행 인수가 됩니다.
            if(!CreateProcess(exe,new StringBuilder("\""+exe+"\""),IntPtr.Zero,IntPtr.Zero,false,0x4|0x400,IntPtr.Zero,folder,ref si,out pi)) // SUSPENDED|UNICODE_ENVIRONMENT
                throw new Win32Exception();
            handle=pi.hProcess; // 이 핸들을 쥐고 있어야 게임이 곧바로 끝나도 종료 코드를 읽을 수 있습니다
            try {
                p=Process.GetProcessById(pi.dwProcessId); // 멈춰 있는 동안 잡습니다 (곧바로 끝나면 찾지 못합니다)
                if(skipIntro)PatchIntro(pi.hProcess);
            } catch(Exception ex) { Log.Write("인트로 건너뛰기 실패: "+ex.Message); }
            try {
                if(wide)WideScreen.PatchDisplayMode(pi.hProcess);
            } catch(Exception ex) { Log.Write("와이드 화면 적용 실패: "+ex.Message); }
            finally {
                ResumeThread(pi.hThread);
                CloseHandle(pi.hThread);
            }
            return p??Process.GetProcessById(pi.dwProcessId);
        }

        static void PatchIntro(IntPtr h) {
            var cur=new byte[5]; UIntPtr n;
            for(int k=0;k<IntroSites.Length;k++) {
                if(!ReadProcessMemory(h,(IntPtr)IntroSites[k],cur,(UIntPtr)5,out n))throw new Win32Exception();
                for(int i=0;i<5;i++)if(cur[i]!=IntroCalls[k][i]) { Log.Write("인트로 호출 위치가 예상과 달라 건너뛰지 않습니다."); return; }
            }
            foreach(int site in IntroSites) {
                uint old;
                if(!VirtualProtectEx(h,(IntPtr)site,(UIntPtr)5,0x40,out old))throw new Win32Exception();
                bool ok=WriteProcessMemory(h,(IntPtr)site,Nop5,(UIntPtr)5,out n);
                VirtualProtectEx(h,(IntPtr)site,(UIntPtr)5,old,out old);
                if(!ok)throw new Win32Exception();
            }
            Log.Write("인트로 영상 건너뛰기 적용");
        }

        [StructLayout(LayoutKind.Sequential,CharSet=CharSet.Unicode)]
        struct STARTUPINFO {
            public int cb; public string lpReserved,lpDesktop,lpTitle;
            public int dwX,dwY,dwXSize,dwYSize,dwXCountChars,dwYCountChars,dwFillAttribute,dwFlags;
            public short wShowWindow,cbReserved2; public IntPtr lpReserved2,hStdInput,hStdOutput,hStdError;
        }
        [StructLayout(LayoutKind.Sequential)]
        struct PROCESS_INFORMATION { public IntPtr hProcess,hThread; public int dwProcessId,dwThreadId; }
        [DllImport("kernel32.dll",SetLastError=true,CharSet=CharSet.Unicode)]
        static extern bool CreateProcess(string app,StringBuilder cmd,IntPtr pa,IntPtr ta,bool inherit,uint flags,IntPtr env,string dir,ref STARTUPINFO si,out PROCESS_INFORMATION pi);
        [DllImport("kernel32.dll",SetLastError=true)] static extern uint ResumeThread(IntPtr t);
        [DllImport("kernel32.dll",SetLastError=true)] static extern bool VirtualProtectEx(IntPtr h,IntPtr addr,UIntPtr size,uint prot,out uint old);

        // ESL 모드(ESL2606Core 등)가 게임 코드를 고치는 작업은 메인 메뉴가 뜨기 전에 끝납니다.
        // 그 뒤에 주입해야 서로 같은 위치를 덮어쓰지 않고, 우리 DLL이 고칠 위치를 정확히 확인할 수 있습니다.
        const int GameStateAddress=0x4ED818,TitleState=9;
        void WaitForTitle() {
            var p=Process;
            IntPtr h=OpenProcess(0x0410,false,p.Id); // QUERY_INFORMATION|VM_READ
            if(h==IntPtr.Zero)return;
            try {
                var clock=Stopwatch.StartNew(); var buf=new byte[2]; long modules=0;
                while(clock.ElapsedMilliseconds<60000) {
                    if(p.HasExited)throw ExitedEarly();
                    UIntPtr read;
                    if(ReadProcessMemory(h,(IntPtr)GameStateAddress,buf,(UIntPtr)2,out read))Trace.State=BitConverter.ToUInt16(buf,0);
                    if(clock.ElapsedMilliseconds>=modules) { ReadModules(p); modules=clock.ElapsedMilliseconds+500; }
                    if(Trace.State==TitleState) {
                        Trace.TitleMs=Trace.Now; Log.Write("메인 메뉴 확인 ("+clock.ElapsedMilliseconds+"ms)"); return;
                    }
                    Thread.Sleep(50);
                }
                Log.Write("메인 메뉴를 확인하지 못해 그대로 주입합니다.");
            } finally { CloseHandle(h); }
        }

        // 실행 중인 게임에 리플레이 재생을 요청합니다. 게임이 메인 메뉴에 있을 때 재생이 시작됩니다.
        public bool RequestPlay(string replay) {
            if(Process==null||Process.HasExited)return false;
            EventWaitHandle ev;
            try { ev=EventWaitHandle.OpenExisting(@"Local\ESL.Launcher.PlayReplay."+Process.Id); }
            catch(WaitHandleCannotBeOpenedException) { return false; }
            using(ev) {
                File.WriteAllText(Path.Combine(AppInfo.DataDirectory,"play-request-"+Process.Id+".txt"),Path.GetFullPath(replay),Encoding.Unicode);
                ev.Set();
            }
            AllowSetForegroundWindow(Process.Id);
            IntPtr w=Process.MainWindowHandle;
            if(w!=IntPtr.Zero) { ShowWindow(w,9); SetForegroundWindow(w); }
            Log.Write("리플레이 재생 요청: "+replay);
            return true;
        }

        static void Inject(Process p,string dll) {
            IntPtr h=OpenProcess(0x043A,false,p.Id); // CREATE_THREAD|VM_OPERATION|VM_WRITE|VM_READ|QUERY_INFORMATION
            if(h==IntPtr.Zero)throw new Win32Exception();
            try {
                byte[] path=Encoding.Unicode.GetBytes(dll+"\0");
                IntPtr mem=VirtualAllocEx(h,IntPtr.Zero,(UIntPtr)path.Length,0x3000,4);
                if(mem==IntPtr.Zero)throw new Win32Exception();
                UIntPtr written;
                if(!WriteProcessMemory(h,mem,path,(UIntPtr)path.Length,out written))throw new Win32Exception();
                IntPtr load=GetProcAddress(GetModuleHandle("kernel32.dll"),"LoadLibraryW");
                IntPtr t=CreateRemoteThread(h,IntPtr.Zero,UIntPtr.Zero,load,mem,0,IntPtr.Zero);
                if(t==IntPtr.Zero)throw new Win32Exception();
                WaitForSingleObject(t,10000); uint code; GetExitCodeThread(t,out code); CloseHandle(t);
                VirtualFreeEx(h,mem,UIntPtr.Zero,0x8000);
                if(code==0)throw new IOException("메뉴 확장 DLL을 불러오지 못했습니다.");
                Log.Write("메뉴 확장 주입 완료 0x"+code.ToString("X8"));
            } finally { CloseHandle(h); }
        }

        void Listen() {
            string name=@"Local\ESL.Launcher.OpenReplays."+Process.Id;
            EventWaitHandle ev=null;
            for(int i=0;i<100&&ev==null;i++) {
                try { ev=EventWaitHandle.OpenExisting(name); }
                catch(WaitHandleCannotBeOpenedException) { if(stop.WaitOne(100))return; }
            }
            if(ev==null) { Log.Write("리플레이 버튼 신호를 찾지 못했습니다(메뉴 확장 미설치)."); return; }
            using(ev) {
                var handles=new WaitHandle[]{ev,stop};
                while(WaitHandle.WaitAny(handles)==0) { var e=OpenReplaysRequested; if(e!=null)e(); }
            }
        }

        public void Dispose() { stop.Set(); IntPtr h=Interlocked.Exchange(ref game,IntPtr.Zero); if(h!=IntPtr.Zero)CloseHandle(h); }

        [DllImport("kernel32.dll",SetLastError=true)] static extern IntPtr OpenProcess(uint access,bool inherit,int pid);
        [DllImport("kernel32.dll",SetLastError=true)] static extern IntPtr VirtualAllocEx(IntPtr h,IntPtr addr,UIntPtr size,uint type,uint protect);
        [DllImport("kernel32.dll",SetLastError=true)] static extern bool VirtualFreeEx(IntPtr h,IntPtr addr,UIntPtr size,uint type);
        [DllImport("kernel32.dll",SetLastError=true)] static extern bool WriteProcessMemory(IntPtr h,IntPtr addr,byte[] buf,UIntPtr size,out UIntPtr written);
        [DllImport("kernel32.dll",SetLastError=true)] static extern IntPtr CreateRemoteThread(IntPtr h,IntPtr attr,UIntPtr stack,IntPtr start,IntPtr param,uint flags,IntPtr id);
        [DllImport("kernel32.dll")] static extern uint WaitForSingleObject(IntPtr h,uint ms);
        [DllImport("kernel32.dll",SetLastError=true)] static extern bool ReadProcessMemory(IntPtr h,IntPtr addr,byte[] buf,UIntPtr size,out UIntPtr read);
        [DllImport("user32.dll")] static extern bool AllowSetForegroundWindow(int pid);
        [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr w);
        [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr w,int cmd);
        [DllImport("kernel32.dll")] static extern bool GetExitCodeProcess(IntPtr h,out uint code);
        [DllImport("kernel32.dll")] static extern bool GetExitCodeThread(IntPtr h,out uint code);
        [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr h);
        [DllImport("kernel32.dll",CharSet=CharSet.Unicode)] static extern IntPtr GetModuleHandle(string name);
        [DllImport("kernel32.dll",CharSet=CharSet.Ansi)] static extern IntPtr GetProcAddress(IntPtr mod,string name);
    }
}
