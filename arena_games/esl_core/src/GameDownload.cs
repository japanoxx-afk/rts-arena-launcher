using System;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Net;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;

namespace Esl {
    // 게임 설치본(ZIP)을 NAS 공유 링크에서 받아 Downloads\rtsarena\[ESL]Syw2plus 에 풉니다.
    // 통합런처(rts-arena-launcher)의 arena_core/net.py·installer.py와 같은 방식입니다:
    // 공유 페이지에서 세션 쿠키와 파일 이름을 얻고 /fsdownload/<id>/<이름>으로 받으며, 끊기면 .part에 이어 받습니다.
    public static class GameDownload {
        public const string ShareUrl="https://akansas.synology.me:5001/sharing/VULMU00Y0";
        const string UserAgent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) ESL-Launcher";
        const long Spare=50L*1024*1024;

        // 통합런처의 기본 설치 위치와 같습니다. 게임마다 폴더 하나를 씁니다.
        public static string Target {
            get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile),"Downloads","rtsarena","[ESL]Syw2plus"); }
        }
        static string WorkFolder { get { return Path.Combine(AppInfo.DataDirectory,"downloads"); } }

        // 받기 → 압축 풀기 → 게임 폴더 확인. progress(단계 이름, 한 양, 전체)는 작업 스레드에서 불립니다.
        public static string Install(string shareUrl,string target,string work,Action<string,long,long> progress,CancellationToken cancel) {
            Directory.CreateDirectory(work);
            string zip=Path.Combine(work,"game.zip");
            if(!File.Exists(zip))Download(shareUrl,zip,progress,cancel);  // 압축을 풀다 멈췄다면 받아 둔 파일을 다시 씁니다
            try { Extract(zip,target,progress,cancel); }
            catch(InvalidDataException ex) { File.Delete(zip); throw new IOException("받은 압축 파일이 손상되었습니다. 다시 시도해 주세요.",ex); }
            if(!GameLocator.IsGameFolder(target)) { File.Delete(zip); throw new IOException("압축은 풀었지만 "+AppInfo.GameExe+"를 찾지 못했습니다.\n위치: "+target); }
            try { File.Delete(zip); } catch(Exception ex) { Log.Write("설치본 삭제 실패: "+ex.Message); }
            return target;
        }
        public static string Install(Action<string,long,long> progress,CancellationToken cancel) { return Install(ShareUrl,Target,WorkFolder,progress,cancel); }

        static HttpWebRequest Request(string url,CookieContainer jar) {
            if(!url.StartsWith("https://",StringComparison.OrdinalIgnoreCase))throw new InvalidOperationException("https 주소만 받을 수 있습니다: "+url);
            ServicePointManager.SecurityProtocol|=SecurityProtocolType.Tls12;
            var r=(HttpWebRequest)WebRequest.Create(url);
            r.CookieContainer=jar; r.UserAgent=UserAgent; r.Timeout=30000; r.ReadWriteTimeout=30000; r.AllowAutoRedirect=false;
            return r;
        }
        static string Text(string url,CookieContainer jar) {
            using(var res=(HttpWebResponse)Request(url,jar).GetResponse())using(var s=new StreamReader(res.GetResponseStream(),Encoding.UTF8))return s.ReadToEnd();
        }
        static string FileName(string text) {
            var m=Regex.Match(text,"\"filename\"\\s*:\\s*(\"(?:[^\"\\\\]|\\\\.)+\")");
            return m.Success?new JavaScriptSerializer().Deserialize<string>(m.Groups[1].Value):null;
        }
        static string Resolve(string share,CookieContainer jar) {
            var m=Regex.Match(share,@"^(https://[^/]+)/sharing/([A-Za-z0-9_-]+)$");
            if(!m.Success)throw new InvalidOperationException("공유 주소 형식이 아닙니다: "+share);
            string site=m.Groups[1].Value,id=m.Groups[2].Value;
            string name=FileName(Text(share,jar))
                ??FileName(Text(site+"/sharing/webapi/entry.cgi?api=SYNO.Core.Sharing.Session&version=1&method=get&sharing_id=%22"+id+"%22",jar));
            return site+"/fsdownload/"+id+"/"+(name==null?"":Uri.EscapeDataString(name));
        }

        static void Download(string share,string zip,Action<string,long,long> progress,CancellationToken cancel) {
            string part=zip+".part";
            for(int failures=0;;) {
                long before=Length(part);
                try { if(Receive(share,part,progress,cancel))break; }
                catch(Exception ex) {
                    if(ex is OperationCanceledException)throw;
                    var web=ex as WebException; var res=web==null?null:web.Response as HttpWebResponse;
                    if(res!=null&&res.StatusCode==HttpStatusCode.NotFound)throw new IOException("게임 다운로드 주소를 찾을 수 없습니다. 공유가 해제되었을 수 있습니다.",ex);
                    if(res!=null&&(int)res.StatusCode==416) { File.Delete(part); before=0; }
                    else if(web==null&&!(ex is IOException)||ex is FatalException||DiskFull(ex))throw;
                    Log.Write("게임 다운로드 끊김: "+ex.Message);
                    if(Length(part)>before)failures=0;
                    if(++failures>=5)throw new IOException("다운로드가 계속 끊깁니다. 다시 시도하면 이어서 받습니다.\n"+ex.Message,ex);
                }
                progress("연결이 끊겨 이어 받는 중…",Length(part),0);
                if(cancel.WaitHandle.WaitOne(2000))throw new OperationCanceledException();
            }
            using(var s=File.OpenRead(part))
                if(s.ReadByte()!='P'||s.ReadByte()!='K') { s.Close(); File.Delete(part); throw new IOException("받은 파일이 ZIP 형식이 아닙니다."); }
            File.Move(part,zip); File.Delete(part+".tag");
        }
        sealed class FatalException : IOException { public FatalException(string m):base(m) {} }
        static long Length(string path) { return File.Exists(path)?new FileInfo(path).Length:0; }
        static bool DiskFull(Exception ex) { int c=System.Runtime.InteropServices.Marshal.GetHRForException(ex)&0xFFFF; return ex is IOException&&(c==112||c==39); }

        // 한 번 연결해 끝까지 받으면 true. 서버 파일이 바뀌었으면(ETag) If-Range 때문에 처음부터 받습니다.
        static bool Receive(string share,string part,Action<string,long,long> progress,CancellationToken cancel) {
            progress("다운로드 주소 확인 중…",0,0);
            var jar=new CookieContainer();
            var req=Request(Resolve(share,jar),jar);
            string tagFile=part+".tag",tag=File.Exists(tagFile)?File.ReadAllText(tagFile):"";
            long have=tag==""?0:Length(part);
            if(have>0) { req.AddRange(have); req.Headers["If-Range"]=tag; }
            cancel.ThrowIfCancellationRequested();
            using(cancel.Register(req.Abort))
            try {
                using(var res=(HttpWebResponse)req.GetResponse()) {
                    if(res.StatusCode!=HttpStatusCode.OK&&res.StatusCode!=HttpStatusCode.PartialContent||(res.ContentType??"").Contains("text/html"))
                        throw new FatalException("파일 대신 웹페이지가 내려왔습니다. 공유 링크가 바뀌었거나 만료되었을 수 있습니다.");
                    if(res.StatusCode!=HttpStatusCode.PartialContent)have=0;
                    long total=res.ContentLength>0?have+res.ContentLength:0,done=have;
                    CheckSpace(Path.GetDirectoryName(part),total-have);
                    File.WriteAllText(tagFile,res.Headers["ETag"]??"");
                    using(var input=res.GetResponseStream())using(var output=new FileStream(part,have>0?FileMode.Append:FileMode.Create,FileAccess.Write)) {
                        var buf=new byte[256*1024]; int n;
                        while((n=input.Read(buf,0,buf.Length))>0) {
                            output.Write(buf,0,n); done+=n; progress("게임 파일 받는 중…",done,total);
                            cancel.ThrowIfCancellationRequested();
                        }
                    }
                    return total==0||done==total;
                }
            } catch(Exception) { cancel.ThrowIfCancellationRequested(); throw; }   // 취소 때문에 난 오류는 취소로 알립니다
        }

        static void CheckSpace(string folder,long need) {
            long free=new DriveInfo(Path.GetPathRoot(Path.GetFullPath(folder))).AvailableFreeSpace;
            if(free<need+Spare)throw new FatalException(String.Format("디스크 공간이 부족합니다. 필요: {0:0.0} GB, 남은 공간: {1:0.0} GB",(need+Spare)/1073741824.0,free/1073741824.0));
        }

        public static void Extract(string zip,string target,Action<string,long,long> progress,CancellationToken cancel) {
            string root=Path.GetFullPath(target).TrimEnd('\\'); Directory.CreateDirectory(root);
            // UTF-8 표시가 없는 이름은 한국어 윈도우 방식(CP949)입니다.
            using(var archive=new ZipArchive(File.OpenRead(zip),ZipArchiveMode.Read,false,Encoding.GetEncoding(949))) {
                var names=archive.Entries.Select(e=>e.FullName.Replace('\\','/')).ToArray();
                // 폴더 하나로 감싼 ZIP이면 그 폴더를 벗깁니다.
                string top=names.Length>0&&names[0].Contains("/")?names[0].Substring(0,names[0].IndexOf('/')+1):null;
                int strip=top!=null&&names.All(n=>n.StartsWith(top,StringComparison.Ordinal))?top.Length:0;
                long total=archive.Entries.Sum(e=>e.Length),done=0;
                CheckSpace(root,total);
                var buf=new byte[256*1024]; string exe=null,exePath=Path.Combine(root,AppInfo.GameExe);
                for(int i=0;i<names.Length;i++) {
                    cancel.ThrowIfCancellationRequested();
                    string name=names[i].Substring(strip); if(name=="")continue;
                    string dest=Path.GetFullPath(Path.Combine(root,name));
                    if(!dest.StartsWith(root+"\\",StringComparison.OrdinalIgnoreCase))throw new FatalException("안전하지 않은 경로가 든 압축 파일입니다: "+name);
                    if(name.EndsWith("/")) { Directory.CreateDirectory(dest); continue; }
                    Directory.CreateDirectory(Path.GetDirectoryName(dest));
                    // 게임 실행 파일은 맨 끝에 이름을 바꿉니다. 중간에 멈춘 폴더를 설치가 끝난 것으로 보지 않기 위해서입니다.
                    if(String.Equals(dest,exePath,StringComparison.OrdinalIgnoreCase))dest=exe=exePath+".part";
                    var entry=archive.Entries[i]; long written=0;
                    using(var input=entry.Open())using(var output=File.Create(dest)) {
                        int n;
                        while((n=input.Read(buf,0,buf.Length))>0) {
                            output.Write(buf,0,n); written+=n; done+=n; progress("압축 푸는 중…",done,total);
                            cancel.ThrowIfCancellationRequested();
                        }
                    }
                    if(written!=entry.Length)throw new InvalidDataException(name);
                    try { File.SetLastWriteTime(dest,entry.LastWriteTime.DateTime); } catch(ArgumentException) {}
                }
                if(exe!=null) { File.Delete(exePath); File.Move(exe,exePath); }
            }
        }
    }

    // 게임 폴더를 찾지 못했을 때: 다운로드할지 묻고, 받는 동안 진행률을 보여 줍니다.
    // OK = 설치 끝(Folder), Retry = 이미 설치된 폴더를 직접 선택, Cancel = 나중에.
    sealed class GameDownloadForm : Form {
        static readonly Color Back=Color.FromArgb(28,24,18),Gold=Color.FromArgb(214,180,110),Text1=Color.FromArgb(230,220,195);
        readonly Label head=new Label(),text=new Label(),amount=new Label();
        readonly ProgressBar bar=new ProgressBar();
        readonly Button yes=new Button(),have=new Button(),later=new Button();
        readonly CancellationTokenSource cancel=new CancellationTokenSource();
        bool running; int lastTick;
        public string Folder { get; private set; }

        public GameDownloadForm(Icon icon) {
            Text="게임 파일 다운로드"; ClientSize=new Size(460,214); FormBorderStyle=FormBorderStyle.FixedDialog; MaximizeBox=MinimizeBox=false;
            StartPosition=FormStartPosition.CenterParent; ShowInTaskbar=false; BackColor=Back; ForeColor=Text1; Font=new Font("맑은 고딕",9f);
            if(icon!=null)Icon=icon;
            head.Bounds=new Rectangle(18,16,424,26); head.ForeColor=Gold; head.Font=new Font("맑은 고딕",12f,FontStyle.Bold); Controls.Add(head);
            text.Bounds=new Rectangle(18,50,424,76); Controls.Add(text);
            bar.Bounds=new Rectangle(18,112,424,18); bar.Maximum=1000; bar.Visible=false; Controls.Add(bar);
            amount.Bounds=new Rectangle(18,136,424,20); amount.Visible=false; Controls.Add(amount);
            Style(yes,"다운로드",18,132); Style(have,"이미 설치되어 있음",158,150); Style(later,"나중에",316,126);
            Ask("게임을 다운로드할까요?","설치된 게임을 찾지 못했습니다. 게임 파일(약 370 MB)을 받아 아래 폴더에 설치합니다. 설치하면 약 800 MB를 씁니다.\n\n"+GameDownload.Target);
            yes.Click+=delegate { Start(); };
            have.Click+=delegate { DialogResult=DialogResult.Retry; };
            later.Click+=delegate { if(running)StopDownload(); else DialogResult=DialogResult.Cancel; };
            CancelButton=later; AcceptButton=yes; later.DialogResult=DialogResult.None;
            FormClosing+=(s,e)=>{ if(running) { e.Cancel=e.CloseReason==CloseReason.UserClosing; StopDownload(); } };
        }
        void Style(Button b,string label,int x,int width) {
            b.Text=label; b.Bounds=new Rectangle(x,166,width,34); b.FlatStyle=FlatStyle.Flat; b.BackColor=Color.FromArgb(36,30,22); b.ForeColor=Gold;
            b.FlatAppearance.BorderColor=Color.FromArgb(150,112,56); b.FlatAppearance.MouseOverBackColor=Color.FromArgb(60,48,32); Controls.Add(b);
        }
        void Ask(string title,string body) { head.Text=title; text.Text=body; text.Height=100; bar.Visible=amount.Visible=false; yes.Visible=have.Visible=true; later.Text="나중에"; later.Enabled=true; }
        void StopDownload() { later.Enabled=false; amount.Text="멈추는 중…"; cancel.Cancel(); }

        void Start() {
            running=true; head.Text="게임을 설치하는 중입니다"; text.Text="설치 위치: "+GameDownload.Target; text.Height=54;
            bar.Value=0; bar.Visible=amount.Visible=true; amount.Text=""; yes.Visible=have.Visible=false; later.Text="취소";
            new Thread(Work){IsBackground=true,Name="game-download"}.Start();
        }
        void Work() {
            string folder=null; Exception error=null;
            try { Log.Write("게임 다운로드 시작 → "+GameDownload.Target); folder=GameDownload.Install(Report,cancel.Token); }
            catch(Exception ex) { error=ex; Log.Write("게임 다운로드 멈춤: "+ex); }
            Ui(delegate {
                running=false;
                if(folder!=null) { Log.Write("게임 설치 완료: "+folder); Folder=folder; DialogResult=DialogResult.OK; }
                else if(error is OperationCanceledException)DialogResult=DialogResult.Cancel;
                else { Ask("게임을 설치하지 못했습니다",error.Message); yes.Text="다시 시도"; }
            });
        }
        void Report(string step,long done,long total) {
            int now=Environment.TickCount;
            if(total>0&&done<total&&unchecked(now-lastTick)<150)return;
            lastTick=now;
            Ui(delegate {
                if(cancel.IsCancellationRequested)return;
                if(total>0)bar.Value=(int)Math.Min(1000,done*1000/total);
                amount.Text=total>0?String.Format("{0}  {1:0} / {2:0} MB ({3}%)",step,done/1048576.0,total/1048576.0,done*100/total):step;
            });
        }
        void Ui(Action a) { try { BeginInvoke(a); } catch(InvalidOperationException) {} }
        protected override void Dispose(bool disposing) { if(disposing)cancel.Cancel(); base.Dispose(disposing); }
    }
}
