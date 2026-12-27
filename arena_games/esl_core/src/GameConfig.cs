using System;
using System.IO;

namespace Esl {
    // 게임 설정 파일 config.hq (468바이트 = 게임 메모리 0x669590의 설정 블록 그대로, 게임이 끝날 때 저장).
    // +8 = 배경음악 켬(0x669598: 전투 시작 0x41B7AF·0x42497B가 1일 때만 음악을 틉니다), +12 = 지금 틀고 있음(0x416670).
    // 배포된 게임 폴더의 config.hq는 이 값이 0이라 배경음악이 나오지 않았습니다.
    public static class GameConfig {
        public const string FileName="config.hq";
        public const int Size=468,MusicOffset=8,PlayingOffset=12;

        // 파일이 없으면 게임이 기본값(배경음악 켬)으로 만듭니다. 크기가 다르면(모르는 판) 건드리지 않습니다.
        public static void SetMusic(string gameFolder,bool on) {
            try {
                string path=Path.Combine(gameFolder,FileName);
                if(!File.Exists(path))return;
                byte[] data=File.ReadAllBytes(path);
                if(data.Length!=Size)return;
                int want=on?1:0;
                if(BitConverter.ToInt32(data,MusicOffset)==want&&BitConverter.ToInt32(data,PlayingOffset)==want)return;
                Array.Copy(BitConverter.GetBytes(want),0,data,MusicOffset,4);
                Array.Copy(BitConverter.GetBytes(want),0,data,PlayingOffset,4);
                File.WriteAllBytes(path,data);
                Log.Write("배경음악 설정: "+(on?"켬":"끔")+" (config.hq)");
            } catch(Exception ex) { Log.Write("배경음악 설정 실패: "+ex.Message); }
        }
    }
}
