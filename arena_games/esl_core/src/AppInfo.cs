using System;

namespace Esl {
    public static class AppInfo {
        // 릴리스 태그 v<Version>과 같아야 합니다. 빌드 스크립트와 GitHub Actions가 이 값을 읽습니다.
        public const string Version="0.5.15";
        public const string Repository="japanoxx-afk/esl";
        public const string GameExe="[ESL]Syw2plus.exe";
        public const string KakaoUrl="https://open.kakao.com/o/gjj0UKSc";
        public const string LauncherAsset="ESLLauncher.exe";
        public const string ReplayExtension=".eslreplay";

        public static string DataDirectory {
            get { return System.IO.Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"ESL"); }
        }
    }
}
