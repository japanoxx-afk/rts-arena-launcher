using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Net;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;

namespace Esl {
    // 인터넷 대전 리플레이를 전적 사이트 RTS ARENA(rtsarena, POST /api/esl/replays)에 자동으로 올립니다.
    // 30초마다 리플레이 폴더를 살펴 '네트워크 대전이고 사람이 둘 이상'인 기록만 보냅니다.
    // 혼자하기·시나리오·컴퓨터전, 끝 표시가 없는(비정상 종료) 기록은 보내지 않습니다.
    // 승패는 rtsarena 서버 경기면 그 서버 전적(matches.json)에서, 충무공넷 경기면 리플레이에 적힌 결과(result=)에서 읽습니다.
    public static class ArenaUpload {
        public const string DefaultSite="http://112.159.73.235:30013";
        public const string PublicSite="https://akansas.synology.me";   // 사람이 브라우저로 여는 주소(리버스 프록시, HTTPS)
        const long MaxBytes=32L*1024*1024;      // 사이트 제한과 같음 (rtsarena arena/games/esl.py)
        const int SettleSeconds=15;             // 저장이 끝난(.partial → .eslreplay) 뒤 조금 기다립니다
        static string StateFile { get { return Path.Combine(AppInfo.DataDirectory,"arena-upload.json"); } }
        static readonly object Gate=new object();
        static Timer timer;
        static Func<string> folderSource;
        static string site=DefaultSite;
        static int busy;
        public static string Status="";
        public static event Action<string> StatusChanged;

        public static void Start(Func<string> replayFolder,string url) {
            folderSource=replayFolder; site=String.IsNullOrEmpty(url)?DefaultSite:url.TrimEnd('/');
            if(timer==null)timer=new Timer(delegate { ScanSafe(); },null,5000,30000);
        }
        public static void Stop() { if(timer!=null) { timer.Dispose(); timer=null; } }
        public static bool Running { get { return timer!=null; } }

        static void Report(string text) { Status=text; var h=StatusChanged; if(h!=null)try { h(text); } catch {} }
        static void ScanSafe() {
            if(Interlocked.Exchange(ref busy,1)==1)return;
            try { string folder=folderSource==null?null:folderSource(); if(folder!=null)Scan(folder,site,ArenaSecret.Token,DateTime.UtcNow); }
            catch(Exception e) { Log.Write("전적 사이트 업로드 오류: "+e.Message); }
            finally { Interlocked.Exchange(ref busy,0); }
        }

        // 파일마다(이름|크기|수정 시각) 결과를 저장합니다: uploaded·created·merged·duplicate, skipped:<이유>, rejected:<메시지>.
        // 연결·서버·키 오류는 저장하지 않아 다음 차례에 다시 시도합니다. 처리한 파일마다 한 줄을 돌려줍니다(시험용).
        public static List<string> Scan(string folder,string url,string token,DateTime nowUtc) {
            var handled=new List<string>();
            if(!Directory.Exists(folder))return handled;
            Dictionary<string,string> state;
            lock(Gate)state=Load();
            int sent=0,failed=0; string lastError=null;
            foreach(string file in Directory.GetFiles(folder,"*"+AppInfo.ReplayExtension)) {
                var info=new FileInfo(file);
                if((nowUtc-info.LastWriteTimeUtc).TotalSeconds<SettleSeconds)continue;
                string key=info.Name+"|"+info.Length+"|"+info.LastWriteTimeUtc.Ticks;
                if(state.ContainsKey(key))continue;
                string result,reason=Inspect(file,info.Length);
                if(reason!=null)result="skipped:"+reason;
                else {
                    string error; result=Send(file,url,token,out error);
                    if(result==null) { failed++; lastError=error; handled.Add(info.Name+" retry "+error); continue; }
                    if(!result.StartsWith("rejected:"))sent++;
                    Log.Write("전적 사이트 업로드 "+info.Name+": "+result);
                }
                state[key]=result; handled.Add(info.Name+" "+result);
                lock(Gate)Save(state);
            }
            if(failed>0) { Report("전적 사이트 업로드 실패 ("+lastError+") · 30초 뒤 다시 시도"); Log.Write(Status); }
            else if(sent>0)Report("대전 리플레이 "+sent+"개를 전적 사이트에 올렸습니다");
            return handled;
        }

        // null = 올림. 아니면 올리지 않는 이유(single·computer·format·size).
        public static string Inspect(string file,long length) {
            if(length<=0||length>MaxBytes)return "size";
            ReplayMeta meta; Dictionary<uint,byte[]> sections;
            try {
                using(var s=File.OpenRead(file))meta=ReplayFile.ReadMeta(s);
                sections=ReplayFile.ReadSections(file);
            } catch(Exception) { return "format"; }
            byte[] infoText;
            bool net=sections.TryGetValue(ReplayFile.TagInfo,out infoText)&&
                Encoding.ASCII.GetString(infoText).Split('\n').Any(l=>l.Trim()=="net=1");
            if(!net)return "single";
            var names=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            foreach(var p in meta.Players??new List<ReplayPlayer>())
                if(p!=null&&p.Human&&!String.IsNullOrEmpty(p.Name)&&p.Name.Trim().Length>0)names.Add(p.Name.Trim());
            return names.Count>=2?null:"computer";
        }

        // 저장할 결과 또는 null(일시적 실패: 연결, 서버 오류, 업로드 키).
        static string Send(string file,string url,string token,out string error) {
            error=null;
            try {
                byte[] data=File.ReadAllBytes(file);
                var request=(HttpWebRequest)WebRequest.Create(url.TrimEnd('/')+"/api/esl/replays");
                request.Method="POST"; request.ContentType="application/octet-stream"; request.UserAgent="ESL-Launcher/"+AppInfo.Version;
                request.Timeout=60000; request.ReadWriteTimeout=60000; request.ContentLength=data.Length;
                request.Headers["X-Arena-Token"]=token??"";
                request.Headers["X-Filename"]=Uri.EscapeDataString(Path.GetFileName(file));
                using(var body=request.GetRequestStream())body.Write(data,0,data.Length);
                using(var response=(HttpWebResponse)request.GetResponse())return StatusOf(Read(response),"uploaded");
            } catch(WebException e) {
                var response=e.Response as HttpWebResponse;
                if(response!=null)using(response) {
                    int code=(int)response.StatusCode; string text=Read(response);
                    if(code==422||code==413||code==400)return "rejected:"+Message(text);
                    error=code==401||code==403?"업로드 키가 맞지 않습니다 · 런처 업데이트 필요":"서버 응답 "+code; return null;
                }
                error="연결 실패"; return null;
            } catch(IOException e) { error=e.Message; return null; }
        }
        static string Read(HttpWebResponse r) { using(var s=new StreamReader(r.GetResponseStream(),Encoding.UTF8))return s.ReadToEnd(); }
        static Dictionary<string,object> Json(string text) { try { return new JavaScriptSerializer().Deserialize<Dictionary<string,object>>(text); } catch(Exception) { return null; } }
        static string StatusOf(string text,string fallback) { var j=Json(text); object v; return j!=null&&j.TryGetValue("status",out v)&&v!=null?Convert.ToString(v):fallback; }
        static string Message(string text) { var j=Json(text); object v; return j!=null&&j.TryGetValue("message",out v)&&v!=null?Convert.ToString(v):"거절됨"; }

        static Dictionary<string,string> Load() {
            try {
                if(File.Exists(StateFile)) {
                    var d=new JavaScriptSerializer().Deserialize<Dictionary<string,string>>(File.ReadAllText(StateFile,Encoding.UTF8));
                    if(d!=null)return d;
                }
            } catch(Exception) {}
            return new Dictionary<string,string>();
        }
        static void Save(Dictionary<string,string> state) {
            try {
                Directory.CreateDirectory(AppInfo.DataDirectory);
                if(state.Count>2000) {      // 최근 1000개만 남깁니다
                    var keep=state.Skip(state.Count-1000).ToList(); state.Clear();
                    foreach(var kv in keep)state[kv.Key]=kv.Value;
                }
                string tmp=StateFile+".tmp";
                File.WriteAllText(tmp,new JavaScriptSerializer().Serialize(state),Encoding.UTF8);
                if(File.Exists(StateFile))File.Delete(StateFile);
                File.Move(tmp,StateFile);
            } catch(IOException) {} catch(UnauthorizedAccessException) {}
        }
    }
}
