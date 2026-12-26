using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Net;
using System.Security.Cryptography;
using System.Security.Principal;
using System.Text;
using System.Text.RegularExpressions;
using System.Web.Script.Serialization;
using Microsoft.Win32;

namespace Esl {
    public sealed class ReportError { public string Title,Message,Trace,Kind; }
    // 리포트를 만들 재료. Launch는 이 런처가 마지막으로 게임을 켠 기록입니다.
    public sealed class ReportSource { public string GameFolder; public Settings Settings; public LaunchTrace Launch; }
    public sealed class ReportSent { public string Id,Share; }
    public sealed class ReportException : IOException { public ReportException(string m):base(m) {} }

    public static class ReportText {
        // 다른 프로그램이 쓰고 있는 기록도 읽습니다. 끝의 limit 바이트만. 없으면 빈 글.
        public static string Tail(string path,int limit) {
            try {
                using(var f=new FileStream(path,FileMode.Open,FileAccess.Read,FileShare.ReadWrite|FileShare.Delete)) {
                    if(f.Length>limit)f.Seek(-limit,SeekOrigin.End);
                    var b=new byte[(int)(f.Length-f.Position)]; int n=0,k;
                    while(n<b.Length&&(k=f.Read(b,n,b.Length-n))>0)n+=k;
                    return Decode(b,n);
                }
            } catch(IOException) {} catch(UnauthorizedAccessException) {} catch(ArgumentException) {} catch(NotSupportedException) {}
            return "";
        }
        // 런처 기록은 UTF-8, 게임 안 DLL의 기록은 윈도우 문자 집합입니다. 줄마다 UTF-8로 읽어 보고 안 되면 바꿉니다.
        static string Decode(byte[] b,int n) {
            var strict=new UTF8Encoding(false,true); var s=new StringBuilder();
            for(int i=0;i<n;) {
                int e=Array.IndexOf(b,(byte)10,i,n-i); e=e<0?n:e+1;
                try { s.Append(strict.GetString(b,i,e-i)); } catch(DecoderFallbackException) { s.Append(Encoding.Default.GetString(b,i,e-i)); }
                i=e;
            }
            return s.ToString();
        }
    }

    // 에러리포트: 전적 사이트 rtsarena의 POST /api/reports (통합런처와 같은 형식, 서버 arena/reports.py). 관리 화면 /admin/reports에 나옵니다.
    public static class ErrorReport {
        public const string Url=ArenaUpload.PublicSite+"/api/reports";
        const int MaxAttach=1400000; // 서버 한도: 항목 하나 200만 자, 요청 4MB
        public static readonly string[] Kinds={"error","desync","join","other"};
        public static readonly string[] KindNames={"게임 실행 오류","게임 중 튕김·무승부","방 입장 튕김","기타"};

        public static Dictionary<string,object> Build(ReportSource src,string kind,string description,ReportError error,string replay) {
            var sections=new List<object>(); var files=new List<object>(); object match=null;
            Action<string,Func<string>> add=(name,text)=>{
                string t; try { t=text(); } catch(Exception ex) { t="모으지 못함: "+ex.Message; }
                sections.Add(new Dictionary<string,object>{{"name",name},{"text",t}});
            };
            if(replay!=null)add("첨부한 경기 요약",()=>Replay(replay,files,out match));
            add("마지막 게임 실행",()=>src.Launch==null?"이번에 런처를 켠 뒤 게임을 실행하지 않음":src.Launch.Text());
            add("지금 켜져 있는 같은 계열 프로그램",()=>"켜져 있다는 표시: "+(GameInstance.Held()?"있음":"없음")+"\n"+
                String.Join("\n",GameInstance.Others().Select(g=>g.Label+" pid "+g.Pid+" "+g.Path).ToArray()));
            add("설치·설정",()=>Install(src));
            add("PC",Machine);
            add("호환성 설정",()=>Compatibility(src.GameFolder));
            add("윈도우 오류 기록 (최근 7일)",WindowsErrors);
            add("dxwnd.ini",()=>src.GameFolder==null?"":DxWnd(ReportText.Tail(Path.Combine(src.GameFolder,"dxwnd","dxwnd.ini"),64*1024)));
            add("ESL_error.log",()=>src.GameFolder==null?"":ReportText.Tail(Path.Combine(src.GameFolder,"ESL_error.log"),8000));
            add("launcher.log (끝부분)",()=>ReportText.Tail(Path.Combine(AppInfo.DataDirectory,"launcher.log"),60000));
            add("menu-hook.log (끝부분)",()=>ReportText.Tail(CrashNotice.LogPath,60000));
            add("mmp2p.log (끝부분)",()=>src.GameFolder==null?"":ReportText.Tail(Path.Combine(src.GameFolder,"mmp2p.log"),12000));
            return new Dictionary<string,object>{
                {"app","ESL-Launcher"},{"app_version",AppInfo.Version},{"created",DateTimeOffset.Now.ToString("yyyy-MM-ddTHH:mm:sszzz")},
                {"kind",kind},{"game","esl"},{"engine_version",AppInfo.Version},{"os",Windows()},{"frozen",true},
                {"description",(description??"").Trim()},
                {"error",error==null?null:new Dictionary<string,object>{{"title",error.Title??""},{"message",error.Message??""},{"traceback",error.Trace??""}}},
                {"match",match},{"sections",sections},{"attachments",files}
            };
        }

        // 보내기 전에 보여 줄 글.
        public static string Preview(Dictionary<string,object> r) {
            var b=new StringBuilder();
            b.AppendLine("ESL 런처 "+r["app_version"]+" · "+r["os"]+" · "+r["created"]).AppendLine();
            foreach(Dictionary<string,object> f in (List<object>)r["attachments"])b.AppendLine("[첨부] "+f["name"]+" ("+f["size"]+" 바이트)").AppendLine();
            if((string)r["description"]!="")b.AppendLine("[설명]").AppendLine((string)r["description"]).AppendLine();
            var e=r["error"] as Dictionary<string,object>;
            if(e!=null)b.AppendLine("[오류] "+e["title"]).AppendLine((string)e["message"]).AppendLine((string)e["traceback"]).AppendLine();
            foreach(Dictionary<string,object> s in (List<object>)r["sections"])b.AppendLine("===== "+s["name"]+" =====").AppendLine((string)s["text"]).AppendLine();
            return Regex.Replace(b.ToString(),"\r?\n","\r\n");
        }

        public static string Json(object value) { return new JavaScriptSerializer{MaxJsonLength=int.MaxValue,RecursionLimit=20}.Serialize(value); }

        public static ReportSent Send(Dictionary<string,object> report,string url) {
            byte[] body=Encoding.UTF8.GetBytes(Json(report));
            ServicePointManager.SecurityProtocol|=SecurityProtocolType.Tls12;
            try {
                var q=(HttpWebRequest)WebRequest.Create(url);
                q.Method="POST"; q.ContentType="application/json; charset=utf-8"; q.UserAgent="ESL-Launcher/"+AppInfo.Version;
                q.Timeout=q.ReadWriteTimeout=30000; q.ContentLength=body.Length; q.Headers["X-Arena-Token"]=ArenaSecret.Token??"";
                using(var s=q.GetRequestStream())s.Write(body,0,body.Length);
                using(var res=(HttpWebResponse)q.GetResponse()) {
                    var j=Parse(Read(res)); string id=Get(j,"id"),share=Get(j,"share");
                    if(id=="")throw new ReportException("서버가 리포트 번호를 주지 않았습니다.");
                    Log.Write("에러리포트 전송: "+id);
                    return new ReportSent{Id=id,Share=share.StartsWith("/r/")?new Uri(new Uri(url),share).ToString():""};
                }
            } catch(WebException ex) {
                var res=ex.Response as HttpWebResponse;
                if(res==null)throw new ReportException("에러리포트 서버에 연결할 수 없습니다. ("+ex.Message+")");
                using(res)throw new ReportException("서버가 에러리포트를 받지 않았습니다. (HTTP "+(int)res.StatusCode+") "+Get(Parse(Read(res)),"message"));
            }
        }
        // 보내지 못했을 때 다운로드 폴더에 남깁니다.
        public static string Save(Dictionary<string,object> report) {
            string dir=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile),"Downloads"); Directory.CreateDirectory(dir);
            string path=Path.Combine(dir,"ESL-error-report-"+DateTime.Now.ToString("yyyyMMdd-HHmmss")+".json");
            File.WriteAllText(path,Json(report),new UTF8Encoding(false)); Log.Write("보내지 못한 에러리포트 저장: "+path);
            return path;
        }
        static string Read(HttpWebResponse r) { try { using(var s=new StreamReader(r.GetResponseStream(),Encoding.UTF8))return s.ReadToEnd(); } catch(IOException) { return ""; } }
        static Dictionary<string,object> Parse(string t) { try { return new JavaScriptSerializer().Deserialize<Dictionary<string,object>>(t); } catch(Exception) { return null; } }
        static string Get(Dictionary<string,object> j,string k) { object v; return j!=null&&j.TryGetValue(k,out v)&&v!=null?v.ToString():""; }

        // ── 내용 ──
        static string Replay(string path,List<object> files,out object match) {
            var i=ReplayLibrary.Describe(path); var m=i.Meta??new ReplayMeta(); string label=i.MapText+" · "+i.PlayersText+" · "+i.DurationText;
            string at=m.Recorded??""; if(at.Length>15)at=at.Substring(0,15);
            match=new Dictionary<string,object>{{"key","esl|"+m.Map+"|"+at+"|"+i.PlayersText},{"label",label}}; // 통합런처와 같은 키: 같은 경기 리포트를 묶습니다
            string text=Path.GetFileName(path)+": "+label+" (기록 "+m.Recorded+", 틱 "+m.Ticks+")";
            if(i.Size>MaxAttach)return text+"\n파일이 커서 첨부하지 않음: "+i.Size+" 바이트";
            byte[] raw=File.ReadAllBytes(path); string hash;
            using(var sha=SHA256.Create())hash=BitConverter.ToString(sha.ComputeHash(raw)).Replace("-","").ToLowerInvariant();
            files.Add(new Dictionary<string,object>{{"name",Path.GetFileName(path)},{"size",raw.Length},{"sha256",hash},{"data",Convert.ToBase64String(raw)}});
            return text;
        }

        static string Install(ReportSource src) {
            var b=new StringBuilder(); string g=src.GameFolder;
            b.AppendLine("런처: "+System.Windows.Forms.Application.ExecutablePath);
            b.AppendLine("게임 폴더: "+(g??"없음"));
            b.AppendLine("설정: "+Json(src.Settings));
            if(g==null)return b.ToString();
            foreach(string n in new[]{AppInfo.GameExe,"[ESL]Syw2plus.dll","ddraw.dll","dplayx.dll","dpwsockx.dll","wsock32.dll","wsock32_org.dll","mswsock.dll","ipxwrapper.dll","_inmm.dll","winmm.dll",
                @"dxwnd\dxwnd.dll",@"plugins\syw2x.asi",@"mods\esl_ext\ESL_Ext.asi",@"mods\independent_ai\ESL_IndependentAI_Phase3.dll",@"mods\legacy_combat\ESL_LegacyCombat.dll","ESLData","ESLData.hq","Data","Data.hq","syw2x.ini"}) {
                var f=new FileInfo(Path.Combine(g,n));
                try { b.AppendLine("  "+n+": "+(f.Exists?f.Length+" 바이트, SHA-256 "+ReplayFile.Sha256(f.FullName).Substring(0,16):"없음")); }
                catch(Exception ex) { b.AppendLine("  "+n+": 읽지 못함 ("+ex.Message+")"); }
            }
            string probe=Path.Combine(g,".esl-write-test");
            try { File.WriteAllText(probe,""); File.Delete(probe); b.AppendLine("게임 폴더 쓰기: 가능"); } catch(Exception ex) { b.AppendLine("게임 폴더 쓰기: 불가 ("+ex.Message+")"); }
            return b.ToString();
        }

        static string Windows() {
            try {
                using(var k=Registry.LocalMachine.OpenSubKey(@"SOFTWARE\Microsoft\Windows NT\CurrentVersion")) {
                    int build; int.TryParse(k.GetValue("CurrentBuildNumber") as string,out build);
                    string name=(k.GetValue("ProductName") as string)??"Windows"; if(build>=22000)name=name.Replace("Windows 10","Windows 11"); // 윈도우 11도 이 값은 10으로 적혀 있습니다
                    return name+" "+k.GetValue("DisplayVersion")+" ("+build+"."+k.GetValue("UBR")+") "+(Environment.Is64BitOperatingSystem?"64비트":"32비트");
                }
            } catch(Exception) { return Environment.OSVersion.VersionString; }
        }

        static string Machine() {
            var b=new StringBuilder();
            b.AppendLine(Windows()+" · .NET "+Environment.Version+" · 문자 집합 "+Encoding.Default.CodePage);
            using(var id=WindowsIdentity.GetCurrent())b.AppendLine("런처 관리자 권한: "+(new WindowsPrincipal(id).IsInRole(WindowsBuiltInRole.Administrator)?"예":"아니요"));
            foreach(var s in System.Windows.Forms.Screen.AllScreens)b.AppendLine("화면: "+s.Bounds.Width+"x"+s.Bounds.Height+(s.Primary?" (주 모니터)":""));
            string sys=Environment.GetFolderPath(Environment.SpecialFolder.SystemX86);
            foreach(string n in new[]{"dplayx.dll","dpwsockx.dll","ddraw.dll","d3d9.dll","d3dx9_43.dll","winmm.dll"}) {
                string p=Path.Combine(sys,n); b.AppendLine("  "+p+": "+(File.Exists(p)?FileVersionInfo.GetVersionInfo(p).FileVersion:"없음"));
            }
            b.AppendLine("그래픽 카드: "+Wmi(@"root\cimv2","SELECT Name,DriverVersion FROM Win32_VideoController","Name","DriverVersion"));
            b.AppendLine("백신: "+Wmi(@"root\SecurityCenter2","SELECT displayName FROM AntiVirusProduct","displayName"));
            return b.ToString();
        }
        static string Wmi(string scope,string query,params string[] fields) {
            try {
                var o=new System.Management.EnumerationOptions{Timeout=TimeSpan.FromSeconds(5)};
                using(var s=new System.Management.ManagementObjectSearcher(new System.Management.ManagementScope(scope),new System.Management.ObjectQuery(query),o))
                using(var all=s.Get()) {
                    var found=new List<string>();
                    foreach(System.Management.ManagementObject m in all)using(m)found.Add(String.Join(" ",fields.Select(f=>Convert.ToString(m[f])).ToArray()));
                    return found.Count==0?"없음":String.Join(", ",found.ToArray());
                }
            } catch(Exception ex) { return "읽지 못함 ("+ex.Message+")"; }
        }

        // 게임이나 런처 파일에 걸린 호환성 모드·관리자 권한 설정.
        static string Compatibility(string gameFolder) {
            var found=new List<string>();
            foreach(var hive in new[]{RegistryHive.CurrentUser,RegistryHive.LocalMachine})
            foreach(var view in new[]{RegistryView.Registry64,RegistryView.Registry32}) {
                using(var root=RegistryKey.OpenBaseKey(hive,view))using(var k=root.OpenSubKey(@"Software\Microsoft\Windows NT\CurrentVersion\AppCompatFlags\Layers")) {
                    if(k==null)continue;
                    foreach(string n in k.GetValueNames()) {
                        string file=n.Substring(n.LastIndexOf('\\')+1);
                        if(file.IndexOf("syw2plus",StringComparison.OrdinalIgnoreCase)<0&&!String.Equals(n,System.Windows.Forms.Application.ExecutablePath,StringComparison.OrdinalIgnoreCase))continue;
                        string line=n+" = "+k.GetValue(n); if(!found.Contains(line))found.Add(line);
                    }
                }
            }
            return found.Count==0?"없음":String.Join("\n",found.ToArray());
        }

        // 윈도우 응용 프로그램 기록에서 이 게임의 오류(Application Error 1000). 새것부터, 3초까지만 찾습니다.
        static string WindowsErrors() {
            var found=new List<string>(); var clock=Stopwatch.StartNew(); DateTime since=DateTime.Now.AddDays(-7);
            using(var log=new EventLog("Application")) {
                var all=log.Entries;
                for(int i=all.Count-1;i>=0&&found.Count<10&&clock.ElapsedMilliseconds<3000;i--) {
                    var e=all[i]; if(e.TimeGenerated<since)break;
                    if(e.Source!="Application Error")continue;
                    var v=e.ReplacementStrings; if(v==null||v.Length<8||v[0].IndexOf("syw2plus",StringComparison.OrdinalIgnoreCase)<0)continue;
                    found.Add(e.TimeGenerated.ToString("yyyy-MM-dd HH:mm:ss")+" "+v[0]+" · 모듈 "+v[3]+" "+v[4]+" · 예외 0x"+v[6]+" · 위치 0x"+v[7]);
                }
            }
            return found.Count==0?"없음":String.Join("\n",found.ToArray());
        }

        static string DxWnd(string ini) { return String.Join("\n",ini.Split('\n').Select(l=>l.TrimEnd('\r')).Where(l=>l!=""&&!l.StartsWith("icon")).ToArray()); }
    }
}
