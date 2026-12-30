using System;
using System.IO;
using System.Text;
using System.Linq;
using System.Collections.Generic;
using System.Web.Script.Serialization;
namespace Myth {
 public sealed class ReplayInfo {
  public int Format=1,Rules=1,Mode,Frames,FirstTick,LastTick,TickMilliseconds=60;
  public string GameSHA256,PatchSHA256,EngineSHA256,InitialSHA256,CommandsSHA256,RecordedAt;
  public int[] Players;
  // Player names by slot (0.7.5+). Older recordings have none: the save does not contain them.
  public string[] PlayerNames;
 }
 public sealed class ReplayPlayer {public int Slot;public string Nation,Name;public bool Human;}
 public sealed class ReplayDetails {public string Map="";public int Width,Height;public ReplayPlayer[] Players=new ReplayPlayer[0];}
 public static class ReplayArchive {
  public const int Limit=128*1024*1024;
  static readonly byte[] Magic=Encoding.ASCII.GetBytes("MYTHPK01");
  static bool Digest(string text){return text!=null&&text.Length==64&&text.All(c=>c>='0'&&c<='9'||c>='a'&&c<='f');}
  static byte[] ReadBytes(BinaryReader reader,int max){int n=reader.ReadInt32();if(n<1||n>max||n>reader.BaseStream.Length-reader.BaseStream.Position)throw new InvalidDataException("리플레이 데이터 크기가 올바르지 않습니다.");byte[] b=reader.ReadBytes(n);if(b.Length!=n)throw new EndOfStreamException();return b;}
  static void Put(BinaryWriter writer,byte[] data){writer.Write(data.Length);writer.Write(data);}
  static readonly Encoding Korean=Encoding.GetEncoding(949);
  static string Text(byte[] bytes,int offset,int max){int n=0;while(n<max&&offset+n<bytes.Length&&bytes[offset+n]!=0)n++;return Korean.GetString(bytes,offset,n).Trim();}
  // names.bin is the game's own table: eight 15-byte CP949 slots.
  public static string[] DecodeNames(byte[] table){if(table==null||table.Length!=120)return null;var names=new string[8];for(int i=0;i<8;i++)names[i]=Text(table,i*15,14);return names;}
  public static byte[] EncodeNames(string[] names){
   if(names==null||names.Length!=8)return null;byte[] table=new byte[120];
   for(int i=0;i<8;i++){byte[] b=Korean.GetBytes(names[i]??"");if(b.Length>14)return null;Buffer.BlockCopy(b,0,table,i*15,b.Length);}
   return table;
  }
  // Map, players and factions from the native save that starts every recording (V1.070KR layout, written by 0048D330):
  // +46 map block (name at +8, width/height at +8C/+8E) ... state block A6E9A8 (C034C bytes, players at B137BC, 33D4 each:
  // +0 faction (1 고구려 2 백제 3 신라 4 고려, 6 observer), +1 slot, +2 0=human 1=computer, +3 slot bit), 13C, 168, then one 904-byte record per live unit (+75 type, +76 owner).
  // The state block is located from the end of the file; anything unexpected yields null and the caller shows less.
  const int StateSize=0xc034c,AfterState=0x13c+0x168,UnitSize=0x904,PlayerSize=0x33d4,PlayersAt=0xb137bc-0xa6e9a8;
  // Faction code in the player table: 1 고구려, 2 백제, 3 신라, 4 고려 (the nation of the V1.06 patch; it starts with the
  // same worker and hero as 고구려, so the start units cannot tell them apart). "Random" is already resolved when the
  // battle starts. Until 2026-12-31 code 4 was read as random and every 고려 player was shown as 고구려.
  // With code 0 this names the nation of a start unit (used only to notice that a slot has units).
  static string Nation(int code,int worker){
   if(code==1)return "고구려";if(code==2)return "백제";if(code==3)return "신라";if(code==4)return "고려";
   if(worker==23||worker==7)return "고구려";if(worker==20||worker==31)return "백제";if(worker==4||worker==21)return "신라";
   return "";
  }
  public static ReplayDetails Describe(byte[] initial,string[] names){
   try{
    if(initial==null||initial.Length<0x46+0xb0+StateSize+AfterState)return null;
    var details=new ReplayDetails{Map=Text(initial,0x46+8,0x40),Width=BitConverter.ToInt16(initial,0x46+0x8c),Height=BitConverter.ToInt16(initial,0x46+0x8e)};
    if(details.Width<1||details.Height<1||details.Width>160||details.Height>160)return null;
    for(int units=0;units<1200;units++){
     long state=(long)initial.Length-StateSize-AfterState-(long)units*UnitSize;if(state<0x46+0xb0)break;
     int players=(int)state+PlayersAt;bool match=true;
     for(int i=0;i<8&&match;i++){int at=players+i*PlayerSize;match=initial[at]<=6&&initial[at+1]==i&&initial[at+2]<=1&&initial[at+3]==1<<i;}
     if(!match)continue;
     int[] worker=new int[8];int first=(int)state+StateSize+AfterState;
     for(int u=0;u<units;u++){int type=initial[first+u*UnitSize+0x75],owner=initial[first+u*UnitSize+0x76];if(owner<8&&worker[owner]==0&&Nation(0,type)!="")worker[owner]=type;}
     var list=new List<ReplayPlayer>();
     for(int i=0;i<8;i++){int at=players+i*PlayerSize,code=initial[at];if(code==0||code>=5)continue;
      list.Add(new ReplayPlayer{Slot=i,Human=initial[at+2]==0,Nation=Nation(code,worker[i]),Name=names!=null&&names.Length==8?names[i]??"":""});}
     details.Players=list.ToArray();return details;
    }
    return details;
   }catch(ArgumentException){return null;}catch(IndexOutOfRangeException){return null;}
  }
  public static ReplayInfo InspectCommands(byte[] bytes){
   if(bytes.Length<12||bytes.Length>Limit||Encoding.ASCII.GetString(bytes,0,8)!="MYTHRP01")throw new InvalidDataException("명령 기록 형식이 올바르지 않습니다.");
   var info=new ReplayInfo();var players=new SortedSet<int>();uint previousTick=0;bool first=true,ended=false;
   using(var r=new BinaryReader(new MemoryStream(bytes))){r.ReadBytes(8);while(r.BaseStream.Position<r.BaseStream.Length){
    uint tag=r.ReadUInt32();if(tag==UInt32.MaxValue){ended=true;break;}if(tag!=1)throw new InvalidDataException("명령 기록 태그 오류");
    uint tick=r.ReadUInt32();r.ReadUInt32();uint units=r.ReadUInt32();r.ReadUInt32();
    uint after=r.ReadUInt32();r.ReadUInt32();uint afterUnits=r.ReadUInt32();r.ReadUInt32();
    uint result=r.ReadUInt32(),count=r.ReadUInt32();
    if(units>1199||afterUnits>1199||tick>Int32.MaxValue||after>Int32.MaxValue||after<tick||after-tick>1||(!first&&tick!=previousTick)||result>1||count>400)throw new InvalidDataException("프레임 순서 또는 명령 개수 오류");
    if(first)info.FirstTick=(int)tick;first=false;previousTick=after;info.LastTick=(int)after;info.Frames++;
    int[] used=new int[8];for(uint i=0;i<count;i++){
     uint player=r.ReadUInt32();byte[] p=r.ReadBytes(104);if(p.Length!=104||player>=8||++used[player]>50)throw new InvalidDataException("플레이어 명령 오류");
     int command=BitConverter.ToUInt16(p,0),selected=BitConverter.ToUInt16(p,20);
     // Native command table ends at B8FF88: (B8FF88-B8DD80)/24=363.
     if(command<1||command>363||selected>20||BitConverter.ToUInt16(p,12)!=player)throw new InvalidDataException("게임 명령 범위 오류");
     for(int j=0;j<selected;j++){int id=BitConverter.ToUInt16(p,22+4*j);if(id<1||id>1199)throw new InvalidDataException("유닛 식별자 오류");}
     players.Add((int)player);
    }
   }if(!ended||r.BaseStream.Position!=r.BaseStream.Length||first)throw new InvalidDataException("정상 종료되지 않은 리플레이입니다.");}
   info.Players=players.ToArray();return info;
  }
  public static void Create(string target,string session,ReplayInfo identity){
   byte[] initial=File.ReadAllBytes(Path.Combine(session,"initial.dat")),commands=File.ReadAllBytes(Path.Combine(session,"commands.partial"));
   if(initial.Length<1||initial.Length>32*1024*1024)throw new InvalidDataException("시작 세이브 크기 오류");
   var stats=InspectCommands(commands);identity.Frames=stats.Frames;identity.FirstTick=stats.FirstTick;identity.LastTick=stats.LastTick;identity.Players=stats.Players;
   string timing=Path.Combine(session,"timing.txt");int milliseconds;if(File.Exists(timing)&&Int32.TryParse(File.ReadAllText(timing),out milliseconds))identity.TickMilliseconds=milliseconds;
   string names=Path.Combine(session,"names.bin");if(File.Exists(names))identity.PlayerNames=DecodeNames(File.ReadAllBytes(names));
   identity.InitialSHA256=Core.HashBytes(initial);identity.CommandsSHA256=Core.HashBytes(commands);
   byte[] metadata=Encoding.UTF8.GetBytes(new JavaScriptSerializer().Serialize(identity));
   string partial=target+"."+Guid.NewGuid().ToString("N")+".partial";
   try{using(var stream=new FileStream(partial,FileMode.CreateNew,FileAccess.Write,FileShare.None))using(var w=new BinaryWriter(stream)){w.Write(Magic);Put(w,metadata);Put(w,initial);Put(w,commands);w.Flush();stream.Flush(true);}Read(partial,null);File.Move(partial,target);}finally{if(File.Exists(partial))File.Delete(partial);}
  }
  public static ReplayInfo Read(string file,string staging){ReplayDetails details;return Read(file,staging,out details);}
  public static ReplayInfo Read(string file,string staging,out ReplayDetails details){
   details=null;
   byte[] initial,commands;ReplayInfo info;
   using(var stream=File.OpenRead(file))using(var r=new BinaryReader(stream)){
    if(stream.Length>Limit+33L*1024*1024||!r.ReadBytes(8).SequenceEqual(Magic))throw new InvalidDataException("지원하지 않는 리플레이 파일입니다.");
    info=new JavaScriptSerializer().Deserialize<ReplayInfo>(Encoding.UTF8.GetString(ReadBytes(r,65536)));
    if(info==null||info.Format!=1||info.Rules!=1||info.Mode<0||info.Mode>4||info.TickMilliseconds<10||info.TickMilliseconds>1000||!Digest(info.GameSHA256)||!Digest(info.PatchSHA256)||!Digest(info.EngineSHA256)||!Digest(info.InitialSHA256)||!Digest(info.CommandsSHA256))throw new InvalidDataException("리플레이 호환 정보 오류");
    DateTime date;if(!DateTime.TryParse(info.RecordedAt,out date))throw new InvalidDataException("리플레이 날짜 오류");
    initial=ReadBytes(r,32*1024*1024);commands=ReadBytes(r,Limit);
    if(stream.Position!=stream.Length||Core.HashBytes(initial)!=info.InitialSHA256||Core.HashBytes(commands)!=info.CommandsSHA256)throw new InvalidDataException("리플레이 파일이 손상되었습니다.");
   }
   var stats=InspectCommands(commands);
   if(info.Frames!=stats.Frames||info.FirstTick!=stats.FirstTick||info.LastTick!=stats.LastTick||info.Players==null||!info.Players.SequenceEqual(stats.Players))throw new InvalidDataException("리플레이 통계가 기록과 일치하지 않습니다.");
   byte[] table=null;if(info.PlayerNames!=null&&(table=EncodeNames(info.PlayerNames))==null)throw new InvalidDataException("리플레이 플레이어 이름 오류");
   if(staging!=null){Directory.CreateDirectory(staging);File.WriteAllBytes(Path.Combine(staging,"initial.dat"),initial);File.WriteAllBytes(Path.Combine(staging,"commands.bin"),commands);File.WriteAllText(Path.Combine(staging,"timing.txt"),info.TickMilliseconds.ToString());if(table!=null)File.WriteAllBytes(Path.Combine(staging,"names.bin"),table);}
   details=Describe(initial,info.PlayerNames);
   return info;
  }
 }
}
