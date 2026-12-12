using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Net;
using System.Net.Http;
using System.Security.Cryptography;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;

namespace Esl {
    public sealed class GitAsset { public string name; public string browser_download_url; public long size; }
    public sealed class GitRelease { public string tag_name; public string name; public string body; public bool draft,prerelease; public GitAsset[] assets; }

    // GitHub Releases(최신 정식 릴리스)에서 새 런처를 확인하고 SHA-256 검증 후 실행 파일을 교체합니다.
    public static class Updater {
        static string LatestUrl { get { return "https://api.github.com/repos/"+AppInfo.Repository+"/releases/latest"; } }
        static bool busy;
        static Version declined; // 이번 실행에서 '아니요'를 고른 버전은 자동으로 다시 묻지 않습니다

        public static Version ParseTag(string tag) {
            Version v;
            if(tag==null||!Regex.IsMatch(tag,@"^v?\d+\.\d+\.\d+$")||!Version.TryParse(tag.TrimStart('v'),out v))return null;
            return v;
        }

        static HttpClient Client() {
            ServicePointManager.SecurityProtocol|=SecurityProtocolType.Tls12;
            var c=new HttpClient(); c.DefaultRequestHeaders.UserAgent.ParseAdd("ESL-Launcher/"+AppInfo.Version);
            c.DefaultRequestHeaders.Accept.ParseAdd("application/vnd.github+json");
            return c;
        }

        static string AssetUrl(GitRelease r,string name) {
            var a=(r.assets??new GitAsset[0]).Where(x=>x!=null&&x.name==name).ToArray();
            if(a.Length!=1)throw new IOException("릴리스에 "+name+" 파일이 없습니다.");
            Uri u;
            if(!Uri.TryCreate(a[0].browser_download_url,UriKind.Absolute,out u)||u.Scheme!="https"||u.Host!="github.com"||
               !u.AbsolutePath.StartsWith("/"+AppInfo.Repository+"/releases/download/",StringComparison.Ordinal))
                throw new IOException("신뢰할 수 없는 업데이트 주소입니다.");
            return u.AbsoluteUri;
        }

        // 교체 대상이 이 코드가 들어 있는 런처 파일 자신인지 확인합니다. 다른 프로그램이 런처 코드를 불러 실행하면
        // Application.ExecutablePath가 그 프로그램을 가리키므로, 확인 없이 교체하면 남의 파일을 덮어씁니다.
        public static bool IsLauncher(string exe) {
            var entry=System.Reflection.Assembly.GetEntryAssembly();
            return entry==typeof(Updater).Assembly&&String.Equals(Path.GetFullPath(entry.Location),Path.GetFullPath(exe),StringComparison.OrdinalIgnoreCase);
        }

        // 시작 시 한 번 오래된 교체 파일을 정리합니다.
        // 업데이트 직후에는 이전 프로세스가 아직 끝나지 않았을 수 있어 잠시 재시도합니다.
        public static void CleanupOld() {
            string old=Application.ExecutablePath+".old";
            if(!File.Exists(old))return;
            new System.Threading.Thread(()=>{
                for(int i=0;i<40;i++) {
                    try { if(File.Exists(old))File.Delete(old); return; } catch { System.Threading.Thread.Sleep(500); }
                }
            }){IsBackground=true}.Start();
        }

        public static async Task<bool> CheckAsync(IWin32Window owner,bool interactive,Action<string> status) {
            if(busy)return false;
            if(!IsLauncher(Application.ExecutablePath)) { Log.Write("업데이트 안 함: 실행 파일이 런처가 아닙니다 "+Application.ExecutablePath); return false; }
            busy=true;
            try {
                status("업데이트 확인 중…");
                GitRelease release;
                using(var client=Client()) {
                    client.Timeout=TimeSpan.FromSeconds(15);
                    var res=await client.GetAsync(LatestUrl);
                    if(res.StatusCode==HttpStatusCode.NotFound) { status("배포된 업데이트가 아직 없습니다."); return false; }
                    res.EnsureSuccessStatusCode();
                    release=new JavaScriptSerializer().Deserialize<GitRelease>(await res.Content.ReadAsStringAsync());
                }
                var latest=release==null||release.draft||release.prerelease?null:ParseTag(release.tag_name);
                if(latest==null)throw new IOException("릴리스 정보를 읽을 수 없습니다.");
                if(latest<=new Version(AppInfo.Version)) { status("최신 버전입니다: v"+PatchNotes.CurrentLabel); return false; }

                if(!interactive&&latest==declined) { status("새 버전 v"+latest+"이(가) 있습니다. '지금 업데이트 확인'을 누르면 설치합니다."); return false; }

                string notes=(release.body??"").Trim(); if(notes.Length>800)notes=notes.Substring(0,800)+"…";
                if(MessageBox.Show(owner,"새 런처가 있습니다: v"+PatchNotes.Label(release.body,latest.ToString())+"\n현재 버전: v"+PatchNotes.CurrentLabel+"\n\n"+notes+"\n\n지금 업데이트할까요?",
                    "런처 업데이트",MessageBoxButtons.YesNo,MessageBoxIcon.Information)!=DialogResult.Yes) { declined=latest; status("업데이트를 건너뛰었습니다."); return false; }

                string exe=Application.ExecutablePath,dir=Path.GetDirectoryName(exe);
                string download=Path.Combine(dir,AppInfo.LauncherAsset+".download");
                using(var client=Client()) {
                    client.Timeout=TimeSpan.FromMinutes(5);
                    status("업데이트 다운로드 중…");
                    string expected=(await client.GetStringAsync(AssetUrl(release,AppInfo.LauncherAsset+".sha256"))).Trim().Split(' ','\t','\r','\n')[0];
                    if(!Regex.IsMatch(expected,"^[0-9a-fA-F]{64}$"))throw new IOException("SHA-256 파일 형식이 올바르지 않습니다.");
                    var res=await client.GetAsync(AssetUrl(release,AppInfo.LauncherAsset),HttpCompletionOption.ResponseHeadersRead);
                    res.EnsureSuccessStatusCode();
                    if(res.Content.Headers.ContentLength>64L*1024*1024)throw new IOException("업데이트 파일이 너무 큽니다.");
                    using(var input=await res.Content.ReadAsStreamAsync())using(var output=File.Create(download))await input.CopyToAsync(output);
                    status("무결성 검사 중…");
                    string actual;
                    using(var sha=SHA256.Create())using(var s=File.OpenRead(download))actual=BitConverter.ToString(sha.ComputeHash(s)).Replace("-","");
                    if(!String.Equals(actual,expected,StringComparison.OrdinalIgnoreCase)) { File.Delete(download); throw new IOException("SHA-256 검증 실패: 다운로드 파일이 손상되었습니다."); }
                }
                Install(exe,download);
                Log.Write("업데이트 설치: v"+AppInfo.Version+" → v"+latest);
                Process.Start(new ProcessStartInfo(exe,"--updated"){UseShellExecute=false,WorkingDirectory=dir});
                Application.Exit();
                return true;
            } catch(UnauthorizedAccessException ex) {
                Fail(owner,interactive,status,"런처 폴더에 쓸 권한이 없습니다. 릴리스 페이지에서 직접 받아 주세요.",ex);
            } catch(Exception ex) {
                Fail(owner,interactive,status,"업데이트 확인 실패: "+ex.Message,ex);
            } finally { busy=false; }
            return false;
        }

        // 실행 중인 EXE는 이름 변경이 가능하므로 .old로 옮긴 뒤 새 파일을 넣고, 실패하면 되돌립니다.
        public static void Install(string exe,string download) {
            if(!IsLauncher(exe))throw new InvalidOperationException("런처가 아닌 파일은 교체하지 않습니다: "+exe);
            string old=exe+".old";
            if(File.Exists(old))File.Delete(old);
            File.Move(exe,old);
            try { File.Move(download,exe); }
            catch { File.Move(old,exe); throw; }
        }

        static void Fail(IWin32Window owner,bool interactive,Action<string> status,string message,Exception ex) {
            Log.Write(message+" "+ex);
            status(message);
            if(interactive) {
                if(MessageBox.Show(owner,message+"\n\n릴리스 페이지를 열까요?","런처 업데이트",MessageBoxButtons.YesNo,MessageBoxIcon.Warning)==DialogResult.Yes)
                    try { Process.Start("https://github.com/"+AppInfo.Repository+"/releases/latest"); } catch {}
            }
        }
    }
}
