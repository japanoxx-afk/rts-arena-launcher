using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Web.Script.Serialization;

namespace Esl {
    // .eslreplay 파일 형식 (docs/REPLAY.md 참고)
    //   "ESLRPL01" | uint32 메타 길이 | 메타 JSON(UTF-8) | 섹션들(uint32 태그, uint32 길이, 데이터) | 태그 0xFFFFFFFF
    //   태그 1 = 시작 상태(세이브), 태그 2 = 명령 기록
    public sealed class ReplayPlayer {
        public int Slot; public string Name; public string Nation; public bool Human;
    }
    public sealed class ReplayMeta {
        public int FormatVersion=1;
        public string LauncherVersion;
        public string GameExeSha256;
        public string Recorded;
        public string Map;
        public int DurationSeconds;
        public int Ticks;
        public List<ReplayPlayer> Players=new List<ReplayPlayer>();
    }
    public sealed class ReplayInfo {
        public string Path; public long Size; public DateTime Modified;
        public ReplayMeta Meta; public string Error;
        public bool Valid { get { return Meta!=null && Error==null; } }

        public string MapText { get { return Meta!=null&&!String.IsNullOrEmpty(Meta.Map)?Meta.Map:"-"; } }
        public string PlayersText {
            get {
                if(Meta==null||Meta.Players==null||Meta.Players.Count==0)return "-";
                return String.Join(" vs ",Meta.Players.Select(p=>(String.IsNullOrEmpty(p.Name)?(p.Human?"플레이어":"컴퓨터"):p.Name)+(String.IsNullOrEmpty(p.Nation)?"":"("+p.Nation+")")).ToArray());
            }
        }
        public string DurationText {
            get { if(Meta==null||Meta.DurationSeconds<=0)return "-"; var t=TimeSpan.FromSeconds(Meta.DurationSeconds); return ((int)t.TotalMinutes).ToString("00")+":"+t.Seconds.ToString("00"); }
        }
        public DateTime When {
            get { DateTime d; return Meta!=null&&DateTime.TryParse(Meta.Recorded,out d)?d:Modified; }
        }
    }

    public static class ReplayFile {
        public static readonly byte[] Magic=Encoding.ASCII.GetBytes("ESLRPL01");
        public const int MaxMeta=64*1024;
        public const uint TagInitialState=1,TagCommands=2,TagInfo=4,TagEnd=0xFFFFFFFF;

        public static ReplayMeta ReadMeta(Stream s) {
            var r=new BinaryReader(s);
            byte[] magic=r.ReadBytes(8);
            if(magic.Length!=8||!magic.SequenceEqual(Magic))throw new InvalidDataException("리플레이 파일이 아닙니다.");
            int len=r.ReadInt32();
            if(len<=0||len>MaxMeta)throw new InvalidDataException("리플레이 정보 크기가 올바르지 않습니다.");
            byte[] json=r.ReadBytes(len);
            if(json.Length!=len)throw new InvalidDataException("리플레이 파일이 잘렸습니다.");
            var meta=new JavaScriptSerializer().Deserialize<ReplayMeta>(Encoding.UTF8.GetString(json));
            if(meta==null)throw new InvalidDataException("리플레이 정보를 읽을 수 없습니다.");
            if(meta.FormatVersion!=1)throw new InvalidDataException("지원하지 않는 리플레이 형식입니다: "+meta.FormatVersion);
            return meta;
        }

        // 섹션 구조 전체를 확인합니다(크기 제한, 끝 표시).
        public static Dictionary<uint,byte[]> ReadSections(string path) {
            using(var s=File.OpenRead(path)) {
                ReadMeta(s);
                var r=new BinaryReader(s); var result=new Dictionary<uint,byte[]>();
                while(true) {
                    if(s.Length-s.Position<4)throw new InvalidDataException("리플레이 끝 표시가 없습니다(비정상 종료된 기록).");
                    uint tag=r.ReadUInt32();
                    if(tag==TagEnd) { if(s.Position!=s.Length)throw new InvalidDataException("리플레이 끝에 불필요한 데이터가 있습니다."); return result; }
                    uint len=r.ReadUInt32();
                    if(len>256u*1024*1024||len>s.Length-s.Position)throw new InvalidDataException("리플레이 섹션 크기가 올바르지 않습니다.");
                    if(result.ContainsKey(tag))throw new InvalidDataException("리플레이 섹션이 중복되었습니다.");
                    result[tag]=r.ReadBytes((int)len);
                }
            }
        }

        public static void Write(string path,ReplayMeta meta,IDictionary<uint,byte[]> sections) {
            byte[] json=Encoding.UTF8.GetBytes(new JavaScriptSerializer().Serialize(meta));
            if(json.Length>MaxMeta)throw new InvalidDataException("리플레이 정보가 너무 큽니다.");
            string tmp=path+".partial";
            using(var s=File.Create(tmp))using(var w=new BinaryWriter(s)) {
                w.Write(Magic); w.Write(json.Length); w.Write(json);
                foreach(var kv in sections.OrderBy(k=>k.Key)) { w.Write(kv.Key); w.Write((uint)kv.Value.Length); w.Write(kv.Value); }
                w.Write(TagEnd);
            }
            if(File.Exists(path))File.Delete(path);
            File.Move(tmp,path);
        }

        public static string Sha256(string path) {
            using(var sha=SHA256.Create())using(var s=File.OpenRead(path))
                return BitConverter.ToString(sha.ComputeHash(s)).Replace("-","").ToLowerInvariant();
        }
    }

    public static class ReplayLibrary {
        static readonly string[] Nations={"","조선","일본","명"};

        // 0.3.0 기록에는 참가자 정보가 없어 시작 세이브에서 읽습니다:
        // 맵 크기는 0xD2/0xD4(WORD), 플레이어 표는 [국가, 번호, 컴퓨터, 1<<번호, ~(1<<번호), 번호] 행이 0x3ABC 간격으로 8개.
        static void FillFromStartState(ReplayMeta meta,Dictionary<uint,byte[]> sections) {
            if(meta.Players==null)meta.Players=new List<ReplayPlayer>();
            byte[] s; if(!sections.TryGetValue(ReplayFile.TagInitialState,out s)||s.Length<0x100)return;
            int w=BitConverter.ToUInt16(s,0xD2),h=BitConverter.ToUInt16(s,0xD4);
            if(String.IsNullOrEmpty(meta.Map)&&w>=32&&w<=1024&&h>=32&&h<=1024)meta.Map="혼자하기 "+w+"x"+h;
            const int stride=0x3ABC;
            for(int i=0;i+stride*7+6<s.Length;i++) {
                bool ok=true;
                for(int p=0;p<8&&ok;p++) {
                    int o=i+p*stride;
                    ok=s[o+1]==p&&s[o+3]==(byte)(1<<p)&&s[o+4]==(byte)~(1<<p)&&s[o+5]==p;
                }
                if(!ok)continue;
                for(int p=0;p<8;p++) {
                    int o=i+p*stride, n=s[o];
                    if(n<1||n>3)continue;
                    bool human=s[o+2]==0;
                    meta.Players.Add(new ReplayPlayer{Slot=p,Human=human,Nation=Nations[n],Name=human?"플레이어":"컴퓨터"});
                }
                return;
            }
        }

        // 0.5.12까지는 사용자 지도로 한 경기도 "네트워크 100x100"처럼 모드와 크기만 적었습니다. 이런 기록은 시작 세이브의
        // 전투 설정에서 지도 파일 이름(word 1 = 파일 사용, 바로 뒤 CP949 "이름.map")을 읽습니다. 전적 사이트(esl.py save_map_name)와 같습니다.
        static readonly Regex SaveMap=new Regex("\x01\x00([^\x00-\x1f]{1,59}?\\.[mM][aA][pP])\x00",RegexOptions.CultureInvariant);
        static readonly Dictionary<string,string> mapNames=new Dictionary<string,string>(StringComparer.OrdinalIgnoreCase);   // 파일마다 한 번만 읽습니다
        static bool IsGenericMap(string map) { return String.IsNullOrEmpty(map)||map.StartsWith("네트워크 ",StringComparison.Ordinal)||map.StartsWith("혼자하기 ",StringComparison.Ordinal); }
        static string SaveMapName(string path,FileInfo fi) {
            string key=path+"|"+fi.Length+"|"+fi.LastWriteTimeUtc.Ticks,name;
            if(mapNames.TryGetValue(key,out name))return name;
            name="";
            try {
                byte[] s; var latin=Encoding.GetEncoding(28591);
                if(ReplayFile.ReadSections(path).TryGetValue(ReplayFile.TagInitialState,out s)) {
                    var m=SaveMap.Match(latin.GetString(s));
                    if(m.Success) { name=Encoding.GetEncoding(949).GetString(latin.GetBytes(m.Groups[1].Value)); name=name.Substring(0,name.Length-4).Trim(); }
                    if(name.IndexOfAny(new[]{'\\','/','\uFFFD'})>=0)name="";
                }
            } catch(Exception ex) { Log.Write("리플레이 맵 이름 읽기 실패: "+Path.GetFileName(path)+" "+ex.Message); }
            return mapNames[key]=name;
        }

        public static string UserFolder { get { return Path.Combine(AppInfo.DataDirectory,"Replays"); } }

        public static IEnumerable<string> Folders(string gameFolder) {
            yield return UserFolder;
            if(!String.IsNullOrEmpty(gameFolder))yield return Path.Combine(gameFolder,"Replays");
        }

        public static List<ReplayInfo> Scan(string gameFolder) {
            var list=new List<ReplayInfo>(); var seen=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            foreach(string folder in Folders(gameFolder)) {
                if(!Directory.Exists(folder))continue;
                string[] files;
                try { files=Directory.GetFiles(folder,"*"+AppInfo.ReplayExtension); } catch(Exception ex) { Log.Write("리플레이 폴더 읽기 실패: "+ex.Message); continue; }
                foreach(string f in files) {
                    string full=Path.GetFullPath(f); if(!seen.Add(full))continue;
                    list.Add(Describe(full));
                }
            }
            return list.OrderByDescending(i=>i.When).ToList();
        }

        public static ReplayInfo Describe(string path) {
            var fi=new FileInfo(path);
            var info=new ReplayInfo{Path=path,Size=fi.Length,Modified=fi.LastWriteTime};
            try { using(var s=File.OpenRead(path))info.Meta=ReplayFile.ReadMeta(s); }
            catch(Exception ex) { info.Error=ex.Message; }
            if(info.Meta!=null&&(info.Meta.Players==null||info.Meta.Players.Count==0)) {
                try { FillFromStartState(info.Meta,ReplayFile.ReadSections(path)); }
                catch(Exception ex) { info.Error=ex.Message; }
            }
            if(info.Meta!=null&&IsGenericMap(info.Meta.Map)) {
                string name=SaveMapName(path,fi);
                if(name!="")info.Meta.Map=name;
            }
            return info;
        }
    }
}
