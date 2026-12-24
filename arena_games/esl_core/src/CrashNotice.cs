using System;
using System.Collections.Generic;
using System.IO;
using System.Text;

namespace Esl {
    // 게임이 오류로 꺼졌을 때 게임 안 DLL(native/esl_crash.c)이 menu-hook.log에 남긴 "crash:" 줄을 찾습니다.
    public static class CrashNotice {
        public static string LogPath { get { return Path.Combine(AppInfo.DataDirectory,"menu-hook.log"); } }

        // 그 게임(pid)이 남긴 crash 줄들. 없으면 빈 목록 (정상 종료).
        public static List<string> Lines(int pid) {
            var found=new List<string>();
            try {
                string mark=" pid="+pid+" crash: ";
                using(var f=new FileStream(LogPath,FileMode.Open,FileAccess.Read,FileShare.ReadWrite)) {
                    if(f.Length>256*1024)f.Seek(-256*1024,SeekOrigin.End);   // 끝부분만
                    using(var r=new StreamReader(f,Encoding.Default)) {
                        string line;
                        while((line=r.ReadLine())!=null) {
                            int at=line.IndexOf(mark,StringComparison.Ordinal);
                            if(at>=0)found.Add(line.Substring(at+mark.Length));
                        }
                    }
                }
            } catch {}
            return found;
        }

        // 화면에 보일 한 줄: "게임이 오류로 꺼졌습니다 (위치 …)".
        public static string Summary(List<string> lines) {
            if(lines==null||lines.Count==0)return null;
            string first=lines[0]; int at=first.IndexOf(" at ",StringComparison.Ordinal);
            string where=at>=0?first.Substring(at+4):first;
            int cut=where.IndexOf(", thread",StringComparison.Ordinal); if(cut>0)where=where.Substring(0,cut);
            return "게임이 오류로 꺼졌습니다 ("+where+"). 기록: "+LogPath;
        }
    }
}
