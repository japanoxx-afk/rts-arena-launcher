using System;

namespace Esl {
    public static class AppInfo {
        // 릴리스 태그 v<Version>과 같아야 합니다. 빌드 스크립트와 GitHub Actions가 이 값을 읽습니다.
        public const string Version="0.5.26";
        public const string Repository="japanoxx-afk/esl";
        public const string GameExe="[ESL]Syw2plus.exe";
        public const string KakaoUrl="https://open.kakao.com/o/gjj0UKSc";
        public const string LauncherAsset="ESLLauncher.exe";
        public const string ReplayExtension=".eslreplay";

        // 런처 아이콘(assets/launcher.ico). size를 주면 그 크기에 맞는 그림을 고릅니다. 읽지 못하면 null입니다.
        public static System.Drawing.Icon LoadIcon(System.Drawing.Size? size=null) {
            try {
                using(var s=typeof(AppInfo).Assembly.GetManifestResourceStream("Esl.LauncherIcon"))
                    return s==null?null:size.HasValue?new System.Drawing.Icon(s,size.Value):new System.Drawing.Icon(s);
            } catch(Exception ex) { Log.Write("런처 아이콘을 읽지 못했습니다: "+ex.Message); return null; }
        }

        public static string DataDirectory {
            get { return System.IO.Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"ESL"); }
        }
    }
}
