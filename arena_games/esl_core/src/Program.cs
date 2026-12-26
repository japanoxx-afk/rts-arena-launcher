using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Threading;
using System.Windows.Forms;

namespace Esl {
    static class Program {
        [STAThread]
        static void Main(string[] args) {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.ThreadException+=(s,e)=>{ Log.Write("오류: "+e.Exception); 
                if(LauncherContext.Current!=null)LauncherContext.Current.OfferReport("런처에 오류가 생겼습니다.",e.Exception.Message,e.Exception.ToString(),"error");
                else MessageBox.Show(e.Exception.Message,"ESL 런처 오류",MessageBoxButtons.OK,MessageBoxIcon.Error); };
            Updater.CleanupOld();
            FileAssociation.Register();
            string replay=args.FirstOrDefault(a=>a.EndsWith(AppInfo.ReplayExtension,StringComparison.OrdinalIgnoreCase)&&File.Exists(a));
            bool created;
            using(new Mutex(true,"ESL.Launcher.Singleton",out created)) {
                if(!created&&!args.Contains("--updated")) {
                    if(OpenRequest.Send(replay))return;  // 실행 중인 런처가 창(또는 리플레이 목록)을 앞으로 띄웁니다
                    if(replay==null) { MessageBox.Show("ESL 런처가 이미 실행 중입니다.","ESL 런처"); return; }
                }
                Application.Run(new LauncherContext(Settings.Load(),replay));
            }
        }
    }

    // 이미 실행 중인 런처에 리플레이 파일(없으면 빈 줄 = 런처 창 열기)을 넘깁니다(파일 + 이름 있는 이벤트).
    static class OpenRequest {
        const string EventName="Local\\ESL.Launcher.OpenReplay";
        static string FilePath { get { return Path.Combine(AppInfo.DataDirectory,"open-request.txt"); } }
        public static bool Send(string path) {
            try {
                EventWaitHandle ev;
                if(!EventWaitHandle.TryOpenExisting(EventName,out ev))return false;
                using(ev) { Directory.CreateDirectory(AppInfo.DataDirectory); File.WriteAllText(FilePath,path==null?"":Path.GetFullPath(path),System.Text.Encoding.UTF8); ev.Set(); }
                return true;
            } catch(Exception ex) { Log.Write("리플레이 열기 요청 실패: "+ex.Message); return false; }
        }
        public static void Listen(Action<string> open) {
            var ev=new EventWaitHandle(false,EventResetMode.AutoReset,EventName);
            var t=new Thread(()=>{
                while(ev.WaitOne()) {
                    try { string p=File.ReadAllText(FilePath,System.Text.Encoding.UTF8).Trim(); File.Delete(FilePath); if(p=="")open(null); else if(File.Exists(p))open(p); }
                    catch(Exception ex) { Log.Write("리플레이 열기 요청 읽기 실패: "+ex.Message); }
                }
            }){IsBackground=true,Name="open-request"};
            t.Start();
        }
    }

    // 탐색기에서 .eslreplay를 더블클릭하면 이 런처가 열리도록 현재 사용자 범위(HKCU)에 등록합니다.
    static class FileAssociation {
        const string ProgId="ESL.Replay";
        public static void Register() {
            try {
                string exe=Application.ExecutablePath;
                string command="\""+exe+"\" \"%1\"";
                using(var cmd=Microsoft.Win32.Registry.CurrentUser.OpenSubKey(@"Software\Classes\"+ProgId+@"\shell\open\command"))
                    if(cmd!=null&&String.Equals(cmd.GetValue("") as string,command,StringComparison.OrdinalIgnoreCase))return;
                using(var ext=Microsoft.Win32.Registry.CurrentUser.CreateSubKey(@"Software\Classes\"+AppInfo.ReplayExtension))ext.SetValue("",ProgId);
                using(var p=Microsoft.Win32.Registry.CurrentUser.CreateSubKey(@"Software\Classes\"+ProgId)) {
                    p.SetValue("","ESL 리플레이");
                    using(var icon=p.CreateSubKey("DefaultIcon"))icon.SetValue("","\""+exe+"\",0");
                    using(var c=p.CreateSubKey(@"shell\open\command"))c.SetValue("",command);
                }
                SHChangeNotify(0x08000000,0,IntPtr.Zero,IntPtr.Zero);
                Log.Write("리플레이 파일 연결 등록: "+exe);
            } catch(Exception ex) { Log.Write("리플레이 파일 연결 실패: "+ex.Message); }
        }
        [System.Runtime.InteropServices.DllImport("shell32.dll")]
        static extern void SHChangeNotify(int eventId,int flags,IntPtr item1,IntPtr item2);
    }

    // 런처 창(옵션 선택) → '게임 시작' → 게임 실행(메뉴 확장 주입) → 게임 종료 → 다시 런처 창.
    // 게임 안 '리플레이' 버튼은 목록 창을 게임 위에 띄웁니다.
    sealed class LauncherContext : ApplicationContext {
        readonly Settings settings;
        readonly NotifyIcon tray=new NotifyIcon();
        readonly Control ui=new Control();
        readonly LauncherForm main;
        GameSession session;
        ReplayListForm replays;
        string gameFolder;
        bool checking,exiting;
        public static LauncherContext Current;

        public LauncherContext(Settings settings,string replay) {
            this.settings=settings; Current=this;
            ui.CreateControl();
            main=new LauncherForm(settings);
            main.StartRequested+=()=>StartGame(null);
            main.ReplaysRequested+=()=>ShowReplays(null);
            main.FolderRequested+=()=>ChooseFolder();
            main.UpdateRequested+=()=>CheckUpdate(true);
            main.ReportRequested+=()=>ShowReport(null);
            main.FormClosing+=(s,e)=>{
                if(exiting||e.CloseReason!=CloseReason.UserClosing)return;
                if(GameRunning) { e.Cancel=true; main.Hide(); } // 게임 중에는 창만 숨깁니다
            };
            main.FormClosed+=delegate { if(!exiting)ExitThread(); };

            var menu=new ContextMenuStrip();
            menu.Items.Add("런처 창 열기",null,delegate { ShowMain(); });
            menu.Items.Add("리플레이 목록",null,delegate { ShowReplays(null); });
            menu.Items.Add("에러리포트 보내기",null,delegate { ShowMain(); ShowReport(null); });
            menu.Items.Add(new ToolStripSeparator());
            menu.Items.Add("런처 종료",null,delegate { ExitThread(); });
            tray.ContextMenuStrip=menu; tray.Text="ESL 런처 "+AppInfo.Version; tray.Icon=SystemIcons.Application; tray.Visible=true;
            tray.DoubleClick+=delegate { ShowMain(); };
            ReplayEngine.Launch=PlayReplay;
            OpenRequest.Listen(p=>ui.BeginInvoke((Action)(()=>{ if(p==null)ShowMain(); else ShowReplays(p); })));

            gameFolder=GameLocator.Find(settings); main.SetFolder(gameFolder); UseGameIcon();
            ShowMain();
            if(replay!=null)ShowReplays(replay);
            ui.BeginInvoke((Action)FirstRun);
            ArenaUpload.StatusChanged+=s=>{ try { ui.BeginInvoke((Action)(()=>Status(s))); } catch {} };
            ArenaUpload.Start(()=>ReplayLibrary.UserFolder,null); // 전적 사이트 자동 업로드: 런처가 떠 있는 동안 30초마다 리플레이 폴더를 살핍니다
        }

        void UseGameIcon() {
            if(gameFolder==null)return;
            try { tray.Icon=main.Icon=Icon.ExtractAssociatedIcon(Path.Combine(gameFolder,AppInfo.GameExe)); } catch {}
        }

        void Status(string s) { if(String.IsNullOrEmpty(s))return; Log.Write(s); if(!main.IsDisposed)main.SetStatus(s); }

        // 업데이트는 런처를 다시 시작하므로, 게임 다운로드는 업데이트 확인이 끝난 뒤에 묻습니다.
        async void FirstRun() {
            if(settings.AutoUpdate)await CheckUpdateAsync(false);
            if(gameFolder==null&&!exiting&&!main.IsDisposed&&main.Visible)GetGame();
        }

        async void CheckUpdate(bool interactive) { await CheckUpdateAsync(interactive); }
        async System.Threading.Tasks.Task CheckUpdateAsync(bool interactive) {
            if(checking)return;
            checking=true; main.SetState(GameRunning,true);
            try { if(await Updater.CheckAsync(main,interactive,Status))exiting=true; } // 업데이트하면 새 버전으로 다시 시작합니다
            finally { checking=false; if(!main.IsDisposed)main.SetState(GameRunning,false); }
        }

        void ShowMain() {
            if(main.IsDisposed)return;
            main.SetState(GameRunning,checking);
            main.TopMost=GameRunning;
            main.Show();
            if(main.WindowState==FormWindowState.Minimized)main.WindowState=FormWindowState.Normal;
            main.Activate(); main.BringToFront();
        }

        // 게임을 찾지 못했을 때: 다운로드할지 먼저 묻고, 이미 있으면 폴더를 고르게 합니다.
        bool gettingGame;
        bool GetGame() {
            if(gettingGame)return false;
            gettingGame=true;
            try {
                DialogResult answer; string folder;
                using(var f=new GameDownloadForm(main.Icon)) { answer=f.ShowDialog(main); folder=f.Folder; }
                if(answer==DialogResult.Retry)return ChooseFolder();
                if(answer!=DialogResult.OK)return false;
                SetGameFolder(folder); Status("게임을 설치했습니다: "+folder);
                return true;
            } finally { gettingGame=false; }
        }

        void SetGameFolder(string folder) { gameFolder=Path.GetFullPath(folder); settings.GameFolder=gameFolder; settings.Save(); main.SetFolder(gameFolder); UseGameIcon(); }

        bool ChooseFolder() {
            using(var dlg=new FolderBrowserDialog{Description=AppInfo.GameExe+"가 있는 게임 폴더를 선택하세요.",ShowNewFolderButton=false}) {
                if(gameFolder!=null)dlg.SelectedPath=gameFolder;
                while(dlg.ShowDialog()==DialogResult.OK) {
                    if(GameLocator.IsGameFolder(dlg.SelectedPath)) {
                        SetGameFolder(dlg.SelectedPath); return true;
                    }
                    MessageBox.Show("선택한 폴더에 "+AppInfo.GameExe+"가 없습니다.","게임 폴더",MessageBoxButtons.OK,MessageBoxIcon.Warning);
                }
            }
            return false;
        }

        bool GameRunning { get { return session!=null&&session.Running; } }

        void PlayReplay(IWin32Window owner,string path) {
            if(GameRunning) {
                if(!session.RequestPlay(path)) {
                    MessageBox.Show(owner,"실행 중인 게임에 리플레이 기능이 설치되지 않았습니다.\n게임을 종료한 뒤 다시 재생해 주세요.","리플레이",MessageBoxButtons.OK,MessageBoxIcon.Warning); return;
                }
                if(replays!=null&&!replays.IsDisposed)replays.Hide();
                tray.ShowBalloonTip(5000,"리플레이","게임 메인 메뉴에서 재생이 시작됩니다. 전투 중이면 메인 메뉴로 나가면 시작됩니다.",ToolTipIcon.Info);
                return;
            }
            if(replays!=null&&!replays.IsDisposed)replays.Hide();
            StartGame(path);
        }

        // 게임이 켜지지 못하게 막는 프로그램(이미 켜진 게임, [HQ] 판, 맵 에디터)이 있으면 끝낼지 묻습니다. 계속해도 되면 true.
        static bool CloseOtherGame() {
            bool held=GameInstance.HeldAfter(3000); // 방금 끈 게임이 정리되는 동안은 기다립니다
            var others=GameInstance.Others().Where(g=>held||g.Main).ToArray();
            if(others.Length==0)return true;
            string ask=others.All(g=>g.Main)
                ?"다른 곳에서 실행한 게임이 이미 켜져 있습니다. 화면에 보이지 않으면 끝나지 않고 남은 게임일 수 있습니다.\n\n그 게임을 강제로 끝내고 새로 시작할까요?"
                :GameInstance.Labels(others)+" 프로그램이 켜져 있습니다. 게임과 함께 켤 수 없어, 이대로 시작하면 게임이 바로 종료됩니다.\n\n그 프로그램을 강제로 끝내고 게임을 시작할까요? 저장하지 않은 내용은 사라집니다.";
            Log.Write("이미 켜진 프로그램: "+String.Join(", ",others.Select(g=>g.Label+" pid="+g.Pid+" "+g.Path).ToArray()));
            if(MessageBox.Show(ask,"ESL 런처",MessageBoxButtons.YesNo,MessageBoxIcon.Question,MessageBoxDefaultButton.Button2)!=DialogResult.Yes)return false;
            foreach(var g in others) {
                try { using(var p=Process.GetProcessById(g.Pid)) { Log.Write("남은 게임 종료 pid="+g.Pid); p.Kill(); p.WaitForExit(5000); } }
                catch(Exception ex) { Log.Write("남은 게임 종료 실패: "+ex.Message); }
            }
            var left=others.Where(g=>GameSession.Alive(g.Pid)).ToArray();
            if(left.Length==0)return true;
            MessageBox.Show("프로그램을 끝내지 못했습니다. 작업 관리자에서 "+GameInstance.Labels(left)+"를 끝낸 뒤 다시 시도해 주세요.","ESL 런처",MessageBoxButtons.OK,MessageBoxIcon.Warning);
            return false;
        }

        void StartGame(string playReplay) {
            if(GameRunning) { tray.ShowBalloonTip(3000,"ESL 런처","게임이 이미 실행 중입니다.",ToolTipIcon.Info); return; }
            if(!CloseOtherGame())return;
            if(gameFolder==null&&!GetGame())return;
            if(!String.Equals(settings.GameFolder,gameFolder,StringComparison.OrdinalIgnoreCase)) { settings.GameFolder=gameFolder; settings.Save(); }
            main.Hide();
            Environment.SetEnvironmentVariable("ESL_REPLAY_SPEED",settings.ReplaySpeed.ToString());
            Environment.SetEnvironmentVariable("ESL_HERO_PROFILE",settings.HeroProfile?"1":"0");
            Environment.SetEnvironmentVariable("ESL_NET_SERVER",settings.MatchServer==Settings.RtsArena?Settings.RtsArena:Settings.Chungmugong);
            Exception failed=TryStart(playReplay);
            var exited=failed as GameExitedException;
            // 먼저 켜졌던 게임이 막 정리되던 순간이면 게임이 스스로 끝납니다. 그 표시가 사라졌으면 한 번만 다시 켭니다.
            if(exited!=null&&exited.Trace.SelfExit&&!GameInstance.HeldAfter(3000)) {
                Log.Write("게임이 스스로 끝나 한 번 다시 시작합니다.");
                failed=TryStart(playReplay); exited=failed as GameExitedException;
            }
            if(!GameRunning)ShowMain();
            if(failed==null)return;
            if(exited!=null&&exited.Trace.ClosedByUser) { Status("게임이 메인 메뉴 전에 종료되었습니다."); return; }
            string message=failed.Message+(GameRunning?"\n\n게임은 리플레이 버튼 없이 계속 진행됩니다.":"");
            OfferReport("게임 실행 중 문제가 생겼습니다.",message,exited==null?failed.ToString():null,"error");
        }

        // 게임을 켜 봅니다. 문제가 있으면 그 예외를 돌려줍니다.
        Exception TryStart(string playReplay) {
            if(session!=null)session.Dispose();
            var s=session=new GameSession();
            s.OpenReplaysRequested+=()=>ui.BeginInvoke((Action)(()=>ShowReplays(null)));
            s.Exited+=()=>{ try { ui.BeginInvoke((Action)(()=>{ if(session==s)OnGameExited(); })); } catch {} };
            try { s.Start(gameFolder,settings.RecordReplays,playReplay,settings); return null; }
            catch(Exception ex) { Log.Write("게임 실행/메뉴 확장 실패: "+ex); return ex; }
        }

        void OnGameExited() {
            if(replays!=null&&!replays.IsDisposed&&replays.Visible) { replays.TopMost=false; replays.RefreshList(); } // 리플레이 목록은 그대로 둡니다
            // 오류로 꺼졌으면 게임 안 DLL이 남긴 위치를 알려 줍니다 (정상 종료면 아무 줄도 없음)
            string crash=null;
            try { if(session!=null&&session.Process!=null)crash=CrashNotice.Summary(CrashNotice.Lines(session.Process.Id)); } catch {}
            if(crash!=null)Log.Write(crash);
            main.SetStatus(crash??""); ShowMain();
            if(crash!=null)OfferReport("게임이 오류로 꺼졌습니다.",crash,null,"desync");
            if(settings.AutoUpdate)CheckUpdate(false); // 런처를 켜 둔 채 게임만 다시 켜도 새 버전을 받도록
        }

        // 문제를 알리고, 원하면 그 내용을 담아 에러리포트 창을 엽니다.
        public void OfferReport(string title,string message,string trace,string kind) {
            if(MessageBox.Show(title+"\n"+message+"\n\n원인을 찾을 수 있게 에러리포트를 보낼까요?","ESL 런처",MessageBoxButtons.YesNo,MessageBoxIcon.Warning)==DialogResult.Yes)
                ShowReport(new ReportError{Title=title,Message=message,Trace=trace,Kind=kind});
        }
        void ShowReport(ReportError error) {
            var source=new ReportSource{GameFolder=gameFolder,Settings=settings,Launch=session==null?null:session.Trace};
            using(var f=new ReportForm(source,error,main.Icon)) { f.TopMost=main.TopMost; f.ShowDialog(main.Visible?main:null); }
        }

        void ShowReplays(string select) {
            if(replays==null||replays.IsDisposed) {
                replays=new ReplayListForm(()=>gameFolder,select); replays.SettingsRequested+=ShowMain;
            }
            else if(select!=null)replays.SelectFile(select);
            bool overGame=GameRunning;
            replays.TopMost=overGame;
            if(!replays.Visible)replays.Show();
            replays.RefreshList();
            if(replays.WindowState==FormWindowState.Minimized)replays.WindowState=FormWindowState.Normal;
            replays.Activate(); replays.BringToFront();
        }

        protected override void ExitThreadCore() {
            exiting=true;
            tray.Visible=false; tray.Dispose();
            ArenaUpload.Stop();
            if(session!=null)session.Dispose();
            base.ExitThreadCore();
        }
    }
}
