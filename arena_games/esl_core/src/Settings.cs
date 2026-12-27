using System;
using System.IO;
using System.Text;
using System.Web.Script.Serialization;

namespace Esl {
    public sealed class Settings {
        public const string RtsArena="rtsarena",Chungmugong="chungmugong";
        public string GameFolder;
        public string MatchServer=Chungmugong; // 인터넷 대전(HQNET) 서버. 리플레이 업로드는 어느 쪽이든 rtsarena로 갑니다
        public bool AutoUpdate=true;
        public bool RecordReplays=true;
        public bool SkipIntro=true;
        public bool HeroProfile=true; // 게임 화면 왼쪽 위의 장수 초상화
        public bool Music=true;       // 배경음악: 게임 설정 파일(config.hq)의 배경음악 항목을 이 값으로 맞추고 시작
        public int ReplaySpeed=100;   // 리플레이 시작 배속(%)
        public bool WideScreen=false; // 1024×600 와이드 화면
        public bool Stretch=false;    // 800×600 화면을 16:9로 늘려 표시 (WideScreen이 켜져 있으면 무시)
        public bool Windowed=false;   // 창모드
        public int WindowScale=150;   // 창 크기(%): 게임 화면의 몇 배로 띄울지
        public bool LockMouse=true;   // 창모드에서 마우스를 창 안에 가둠(화면 끝 스크롤이 쉬움)

        static string FilePath { get { return Path.Combine(AppInfo.DataDirectory,"settings.json"); } }

        public static Settings Load() {
            try {
                if(File.Exists(FilePath)) {
                    var s=new JavaScriptSerializer().Deserialize<Settings>(File.ReadAllText(FilePath,Encoding.UTF8));
                    if(s!=null)return s;
                }
            } catch(Exception ex) { Log.Write("설정 읽기 실패: "+ex.Message); }
            return new Settings();
        }

        public void Save() {
            try {
                Directory.CreateDirectory(AppInfo.DataDirectory);
                string tmp=FilePath+".tmp";
                File.WriteAllText(tmp,new JavaScriptSerializer().Serialize(this),Encoding.UTF8);
                if(File.Exists(FilePath))File.Replace(tmp,FilePath,null); else File.Move(tmp,FilePath);
            } catch(Exception ex) { Log.Write("설정 저장 실패: "+ex.Message); }
        }
    }

    public static class Log {
        static readonly object Gate=new object();
        public static void Write(string line) {
            try {
                lock(Gate) {
                    Directory.CreateDirectory(AppInfo.DataDirectory);
                    File.AppendAllText(Path.Combine(AppInfo.DataDirectory,"launcher.log"),
                        DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss")+" "+line+Environment.NewLine,Encoding.UTF8);
                }
            } catch {}
        }
    }

    public static class GameLocator {
        public static bool IsGameFolder(string folder) {
            return !String.IsNullOrEmpty(folder) && File.Exists(Path.Combine(folder,AppInfo.GameExe));
        }

        // 저장된 경로 → 런처 폴더 → 런처 상위 폴더 → 다운로드 폴더 → 런처(통합런처)가 설치하는 폴더 순으로 찾습니다.
        public static string Find(Settings settings) {
            string self=Path.GetDirectoryName(System.Windows.Forms.Application.ExecutablePath);
            string downloads=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile),"Downloads","[ESL]Syw2plus");
            foreach(string c in new[]{settings.GameFolder,self,Path.GetDirectoryName(self),downloads,GameDownload.Target}) {
                try { if(IsGameFolder(c))return Path.GetFullPath(c); } catch {}
            }
            return null;
        }
    }
}
