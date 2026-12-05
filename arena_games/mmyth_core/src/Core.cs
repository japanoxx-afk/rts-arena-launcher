using System;
using System.IO;
using System.Collections.Generic;
using System.Linq;
using System.Security.Cryptography;
using System.Web.Script.Serialization;
using System.Diagnostics;
namespace Myth {
 public sealed class Edit { public int Offset; public string Before,After,Note; }
 public sealed class Recipe { public string SourceSHA256,OutputSHA256,AppendHex; public Edit[] Edits; }
 public sealed class Settings { public string GameDirectory=""; public int Mode=3; public bool Fullscreen=false; public bool AutoUpdate=true; public bool RecordReplay=true; public int MusicVolume=100; public bool Stretch=false; public bool HeroBar=true; public bool SingleCpu=false; public bool ClipCursor=true; public string KeyBindings=""; public bool CommunityServer=true; }

 // Local key translation for the injected engine. A binding "ORIGINAL=NEW"
 // makes the NEW physical key perform the game's ORIGINAL key. The original key
 // is released unless another binding uses it. Only the local window messages
 // change, so every player still sends the same native commands.
 public static class Hotkeys {
  public static readonly int[] Keys=BuildKeys();
  static int[] BuildKeys(){var keys=new System.Collections.Generic.List<int>();for(int k=0x41;k<=0x5a;++k)keys.Add(k);for(int k=0x30;k<=0x39;++k)keys.Add(k);for(int k=0x70;k<=0x7b;++k)keys.Add(k);for(int k=0x60;k<=0x69;++k)keys.Add(k);keys.AddRange(new[]{0x09,0x20,0x08,0x2d,0x2e,0x24,0x23,0x21,0x22,0xba,0xbb,0xbc,0xbd,0xbe,0xbf,0xc0,0xdb,0xdc,0xdd,0xde});return keys.ToArray();}
  public static bool Allowed(int key){return Array.IndexOf(Keys,key)>=0;}
  public static string Name(int key){
   if(key>=0x41&&key<=0x5a||key>=0x30&&key<=0x39)return ((char)key).ToString();
   if(key>=0x70&&key<=0x7b)return "F"+(key-0x6f);
   if(key>=0x60&&key<=0x69)return "숫자패드 "+(key-0x60);
   switch(key){case 0x09:return "Tab";case 0x20:return "Space";case 0x08:return "Backspace";case 0x2d:return "Insert";case 0x2e:return "Delete";case 0x24:return "Home";case 0x23:return "End";case 0x21:return "Page Up";case 0x22:return "Page Down";case 0xba:return ";";case 0xbb:return "=";case 0xbc:return ",";case 0xbd:return "-";case 0xbe:return ".";case 0xbf:return "/";case 0xc0:return "`";case 0xdb:return "[";case 0xdc:return "\\";case 0xdd:return "]";case 0xde:return "'";}
   return "0x"+key.ToString("X2");
  }
  public static System.Collections.Generic.List<int[]> Parse(string text){
   var result=new System.Collections.Generic.List<int[]>();if(String.IsNullOrWhiteSpace(text))return result;
   foreach(string item in text.Split(',')){string[] pair=item.Split('=');int original,pressed;
    if(pair.Length!=2||!Int32.TryParse(pair[0].Trim(),System.Globalization.NumberStyles.HexNumber,null,out original)||!Int32.TryParse(pair[1].Trim(),System.Globalization.NumberStyles.HexNumber,null,out pressed))throw new FormatException("단축키 설정 형식이 올바르지 않습니다.");
    if(!Allowed(original)||!Allowed(pressed))throw new FormatException("지원하지 않는 단축키입니다: "+item);
    if(original==pressed)continue;
    if(result.Exists(r=>r[0]==original))throw new FormatException(Name(original)+" 기능이 두 번 지정되었습니다.");
    if(result.Exists(r=>r[1]==pressed))throw new FormatException(Name(pressed)+" 키가 두 기능에 지정되었습니다.");
    result.Add(new[]{original,pressed});
   }
   return result;
  }
  public static string Format(System.Collections.Generic.IEnumerable<int[]> bindings){return String.Join(",",bindings.Where(b=>b[0]!=b[1]).Select(b=>b[0].ToString("X2")+"="+b[1].ToString("X2")).ToArray());}
  // Engine format: PHYSICAL:LOGICAL pairs, LOGICAL 00 disables the physical key.
  public static string Engine(string text){
   var bindings=Parse(text);var map=new System.Collections.Generic.SortedDictionary<int,int>();
   foreach(var b in bindings)map[b[1]]=b[0];
   foreach(var b in bindings)if(!map.ContainsKey(b[0]))map[b[0]]=0;
   return String.Join(",",map.Select(m=>m.Key.ToString("X2")+":"+m.Value.ToString("X2")).ToArray());
  }
 }
 public static class Core {
  public const string Version="0.7.5";
  // Community server for "인터넷 대전" (HQnet lobby) and the DirectPlay relay. Server code: japanoxx-afk/rts-arena-launcher deploy/mmyth-live.
  public const string OnlineHost="akansas.synology.me",OnlineFallbackIp="112.159.73.235";public const int OnlinePort=6114,RelayPort=6116;
  public static string OnlineIp(){
   try{var lookup=System.Threading.Tasks.Task.Run(()=>System.Net.Dns.GetHostAddresses(OnlineHost));if(lookup.Wait(2500))foreach(var address in lookup.Result)if(address.AddressFamily==System.Net.Sockets.AddressFamily.InterNetwork)return address.ToString();}catch(Exception){}
   return OnlineFallbackIp;
  }
  public static string Home=AppDomain.CurrentDomain.BaseDirectory;
  public static string UserHome=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"1000year");
  public static string Hash(string path) {using(var s=File.OpenRead(path))using(var h=SHA256.Create())return BitConverter.ToString(h.ComputeHash(s)).Replace("-","").ToLowerInvariant();}
  public static string HashBytes(byte[] data) {using(var h=SHA256.Create())return BitConverter.ToString(h.ComputeHash(data)).Replace("-","").ToLowerInvariant();}
  public static byte[] Hex(string s) {return Enumerable.Range(0,s.Length/2).Select(i=>Convert.ToByte(s.Substring(i*2,2),16)).ToArray();}
  public static Settings Load() { try{return new JavaScriptSerializer().Deserialize<Settings>(File.ReadAllText(Path.Combine(UserHome,"settings.json")))??new Settings();}catch{return new Settings();} }
  public static string MusicVolumeFile {get{return Path.Combine(UserHome,"music-volume.txt");}}
  public static void SaveMusicVolume(int volume) {Directory.CreateDirectory(UserHome);string temporary=MusicVolumeFile+"."+Guid.NewGuid().ToString("N")+".tmp";try{File.WriteAllText(temporary,Math.Max(0,Math.Min(100,volume)).ToString(System.Globalization.CultureInfo.InvariantCulture),System.Text.Encoding.ASCII);if(File.Exists(MusicVolumeFile))File.Replace(temporary,MusicVolumeFile,null);else File.Move(temporary,MusicVolumeFile);}finally{if(File.Exists(temporary))File.Delete(temporary);}}
  public static void Save(Settings s) {Directory.CreateDirectory(UserHome);s.MusicVolume=Math.Max(0,Math.Min(100,s.MusicVolume));File.WriteAllText(Path.Combine(UserHome,"settings.json"),new JavaScriptSerializer().Serialize(s));SaveMusicVolume(s.MusicVolume);}
  public static void Log(string s) {try{Directory.CreateDirectory(UserHome);File.AppendAllText(Path.Combine(UserHome,"launcher.log"),DateTime.Now.ToString("s")+" "+s+Environment.NewLine);}catch{}}
  public static byte[] Patch(byte[] source,Recipe r) {
   if(HashBytes(source)!=r.SourceSHA256)throw new IOException("지원하지 않는 게임 실행 파일입니다. V1.070KR 원본 MMyth.exe가 필요합니다.");
   var result=(byte[])source.Clone();
   foreach(var e in r.Edits) {var before=Hex(e.Before);var after=Hex(e.After);if(before.Length!=after.Length||e.Offset<0||e.Offset>result.Length-before.Length||!result.Skip(e.Offset).Take(before.Length).SequenceEqual(before))throw new IOException("패치 원본 바이트 검증 실패: "+e.Note);Buffer.BlockCopy(after,0,result,e.Offset,after.Length);}
   if(!String.IsNullOrEmpty(r.AppendHex))result=result.Concat(Hex(r.AppendHex)).ToArray();
   if(HashBytes(result)!=r.OutputSHA256)throw new IOException("패치 결과 검증 실패");return result;
  }
  public static byte[] Resource(string name) {using(var s=typeof(Core).Assembly.GetManifestResourceStream(name)){if(s==null)throw new IOException("구성 파일 누락: "+name);using(var m=new MemoryStream()){s.CopyTo(m);return m.ToArray();}}}
  public static string Prepare(string directory,int mode,bool fullscreen,string replayPatchHash=null,bool stretch=false) {
   if(mode<0 || mode>4)throw new IOException("지원하지 않는 해상도 설정입니다.");
   directory=Path.GetFullPath(directory);string source=Path.Combine(directory,"MMyth.exe");if(!File.Exists(source)||!Directory.Exists(Path.Combine(directory,"tile")))throw new IOException("MMyth.exe와 tile 폴더가 있는 게임 폴더를 선택하세요.");
   bool legacy=mode==3&&replayPatchHash=="2add14efd120cdfacfc6318e4107d4ad496a352f787311b9c0b9b15082438606";
   bool legacyPortable=mode<2&&replayPatchHash=="76d5ea1ea26702d8fd1edba1c9bbcaf7433e5e736118e1faf23d3480f787d8c2";
   string recipeName=legacy?"Myth.LegacyWide060":legacyPortable?"Myth.LegacyPortable0611":mode==4?"Myth.SvgaRecipe":mode==3?"Myth.WideRecipe":mode==2?"Myth.HDRecipe":"Myth.PortableRecipe";
   if(mode==2&&replayPatchHash=="f0ff328ae4ef632b2e7a70667d3db12890b4ad93c4ff9129437c21708d7d86e2")recipeName="Myth.LegacyHD0612";
   if(mode==3&&replayPatchHash=="f94aecb3d084c44d779b98be054be365148c55321044d36c5321730e0d09093f")recipeName="Myth.LegacyWide0612";
   // 0.6.12-0.7.1 executables (watchtower supply 5), kept for replay playback.
   if(mode<2&&replayPatchHash=="9b7d189c0276cddc245c09457ef10a2937ebab52ed6d1bdac0dc7f14049e9333")recipeName="Myth.LegacyPortable071";
   if(mode==2&&replayPatchHash=="cf95f4f6cc2fb3ad8eb076595ec794d8f10bc68afc7820ed4da6719313d1df82")recipeName="Myth.LegacyHD071";
   if(mode==3&&replayPatchHash=="665354faa4c1cc372a50e93b4fd15dfbf39d91bcbfa775a4f953c14212111127")recipeName="Myth.LegacyWide071";
   if(mode==4&&replayPatchHash=="029f0238c4603b7ed7f62105ea572a9117b4e7334fb4793270220fdbf416d833")recipeName="Myth.LegacySvga071";
   // 0.7.2-0.7.5 executables (HUD in the lower-right corner), kept for replay playback.
   if(mode==2&&replayPatchHash=="3e020d685ef9fe22e724ccd238ac051a665867392a6513cf57bd31390a44e822")recipeName="Myth.LegacyHD075";
   if(mode==3&&replayPatchHash=="2f898794d57e04414dc86cf74cc8535fbdb0f4208b13b25a25dede11216d9be5")recipeName="Myth.LegacyWide075";
   if(mode==4&&replayPatchHash=="e2b3fe3944b22bdef4dcf158ae018f39fa61929a309c1e4769510de5ba232c9e")recipeName="Myth.LegacySvga075";
   var recipe=new JavaScriptSerializer().Deserialize<Recipe>(System.Text.Encoding.UTF8.GetString(Resource(recipeName)));
   byte[] patched=Patch(File.ReadAllBytes(source),recipe);
   string target=Path.Combine(directory,mode==4?"MMyth.SVGA.exe":mode==3?"MMyth.Wide.exe":mode==2?"MMyth.HD.exe":"MMyth.Portable.exe");
   File.WriteAllBytes(target+".partial",patched);if(File.Exists(target))File.Delete(target);File.Move(target+".partial",target);
   if(mode>=2)PreparePanel(directory);
   string dll=Path.Combine(directory,"ddraw.dll"),ini=Path.Combine(directory,"ddraw.ini");
   byte[] wrapper=Resource("Myth.DDraw");
   BackupGraphics(dll);BackupGraphics(ini);
   File.WriteAllBytes(dll,wrapper);
   File.WriteAllText(ini,"[ddraw]\r\nwidth="+(mode==4?800:mode==3?1280:mode==0?640:1024)+"\r\nheight="+(mode==4?600:mode==3?720:mode==0?480:768)+"\r\nwindowed=true\r\nfullscreen="+fullscreen.ToString().ToLowerInvariant()+"\r\nmaintas="+(!stretch).ToString().ToLowerInvariant()+"\r\nboxing=false\r\nadjmouse=true\r\nrenderer=auto\r\nmaxfps=60\r\nvsync=false\r\nsinglecpu="+Load().SingleCpu.ToString().ToLowerInvariant()+"\r\n",System.Text.Encoding.ASCII);
   File.WriteAllText(dll+".1000year-managed",Hash(dll));File.WriteAllText(ini+".1000year-managed",Hash(ini));
   Log("Prepared mode="+mode+" stretch="+stretch+" exe="+target+" SHA256="+Hash(target));return target;
  }
  // Expanded modes centre the HUD vertically and draw the red bar at the bottom centre of the screen,
  // so the bar's strip in the HUD background (x 0..519, y 460..479) would float in mid-screen.
  // fnt\pannelc.spr is the player's own fnt\pannel.spr with that strip made transparent.
  public static void PreparePanel(string directory) {
   string source=Path.Combine(directory,"fnt","pannel.spr"),target=Path.Combine(directory,"fnt","pannelc.spr");
   if(!File.Exists(source))throw new IOException("fnt\\pannel.spr 파일이 없습니다.");
   byte[] cleared=ClearPanelStrip(File.ReadAllBytes(source));
   if(File.Exists(target)&&File.ReadAllBytes(target).SequenceEqual(cleared))return;
   File.WriteAllBytes(target+".partial",cleared);if(File.Exists(target))File.Delete(target);File.Move(target+".partial",target);
  }
  // .spr type 9: u32 9, width, height, frames; frame offsets at 0x4C0; data size at 0xBC8; data from 0xBF4.
  // Each row: 0xFE n = n transparent pixels, any other byte = one palette index (drawn by 004B0F50).
  public static byte[] ClearPanelStrip(byte[] d,int y0=460,int y1=480,int x1=520) {
   if(d.Length<0xBF4||BitConverter.ToInt32(d,0)!=9||BitConverter.ToInt32(d,12)!=1||BitConverter.ToInt32(d,0x4C0)!=0)throw new IOException("pannel.spr 형식이 다릅니다.");
   int w=BitConverter.ToInt32(d,4),h=BitConverter.ToInt32(d,8),pos=0xBF4;
   if(w<x1||h<y1||w>4096||h>4096)throw new IOException("pannel.spr 크기가 다릅니다.");
   var output=new List<byte>(d.Length);var row=new int[w];
   for(int y=0;y<h;y++){
    for(int x=0;x<w;){if(pos>=d.Length)throw new IOException("pannel.spr 자료가 잘렸습니다.");int c=d[pos];if(c==0xFE){if(pos+1>=d.Length)throw new IOException("pannel.spr 자료가 잘렸습니다.");int k=d[pos+1];if(x+k>w)throw new IOException("pannel.spr 자료 오류");for(int i=0;i<k;i++)row[x++]=-1;pos+=2;}else{row[x++]=c;pos++;}}
    if(y>=y0&&y<y1)for(int x=0;x<x1;x++)row[x]=-1;
    for(int x=0;x<w;){if(row[x]<0){int j=x;while(j<w&&row[j]<0&&j-x<255)j++;output.Add(0xFE);output.Add((byte)(j-x));x=j;}else output.Add((byte)row[x++]);}
   }
   var result=new byte[0xBF4+output.Count];Array.Copy(d,result,0xBF4);output.CopyTo(result,0xBF4);
   BitConverter.GetBytes(output.Count).CopyTo(result,0xBC8);return result;
  }
  // The map editor is produced from the player's own original MMyth.exe with a
  // hash-locked recipe; no game executable is distributed with the launcher.
  public static string PrepareEditor(string directory) {
   directory=Path.GetFullPath(directory);string source=Path.Combine(directory,"MMyth.exe");
   if(!File.Exists(source)||!Directory.Exists(Path.Combine(directory,"tile")))throw new IOException("MMyth.exe와 tile 폴더가 있는 게임 폴더를 선택하세요.");
   var recipe=new JavaScriptSerializer{MaxJsonLength=Int32.MaxValue}.Deserialize<Recipe>(System.Text.Encoding.UTF8.GetString(Resource("Myth.MapEditorRecipe")));
   string target=Path.Combine(directory,"MapEditor.exe");
   if(File.Exists(target)&&Hash(target)==recipe.OutputSHA256)return target;
   byte[] patched=Patch(File.ReadAllBytes(source),recipe);
   File.WriteAllBytes(target+".partial",patched);if(File.Exists(target))File.Delete(target);File.Move(target+".partial",target);
   Log("Prepared map editor SHA256="+recipe.OutputSHA256);return target;
  }
  static void BackupGraphics(string file){if(File.Exists(file+".1000year-original")||File.Exists(file+".1000year-absent"))return;if(File.Exists(file))File.Copy(file,file+".1000year-original");else File.WriteAllText(file+".1000year-absent","");}
  public static void RestoreGraphics(string directory) {
   if(GameRunning(directory))throw new IOException("게임을 종료한 뒤 복원하세요.");
   foreach(string name in new[]{"ddraw.dll","ddraw.ini"}){string file=Path.Combine(directory,name),backup=file+".1000year-original";if(File.Exists(backup))File.Copy(backup,file,true);else if(File.Exists(file+".1000year-absent")&&File.Exists(file)&&File.Exists(file+".1000year-managed")&&Hash(file)==File.ReadAllText(file+".1000year-managed"))File.Delete(file);}
   Log("Original graphics restored: "+directory);
  }
  // The launcher itself is named MMyth_launcher_<version>.exe and may live in the game folder.
  public static bool IsLauncherName(string processName){return processName.StartsWith("MMyth_launcher",StringComparison.OrdinalIgnoreCase);}
  public static bool GameRunning(string directory) {foreach(var p in Process.GetProcesses()){using(p){try{if(p.ProcessName.StartsWith("MMyth",StringComparison.OrdinalIgnoreCase)&&!IsLauncherName(p.ProcessName)&&String.Equals(Path.GetDirectoryName(p.MainModule.FileName),Path.GetFullPath(directory),StringComparison.OrdinalIgnoreCase))return true;}catch{}}}return false;}
 }
}

