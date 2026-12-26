using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using System.Windows.Forms;

namespace Esl {
    // 창모드. 게임에 내장된 DxWnd가 dxwnd\dxwnd.ini의 이 게임 대상 설정으로 창을 만듭니다(원래 설정은 화면 전체를 덮는 테두리 없는 창).
    //   coord 0 지정 위치/크기, 1 화면 가운데, 3 화면 전체     sizx·sizy 게임 화면 크기(테두리 제외)
    //   flagg 0x8 테두리 없음   flagi 0x8000 뒤를 검은 창으로 가림   flag 0x4 마우스를 창 안에 가둠
    //   flagg 0x10 비율 유지: 전체 화면에서도 sizx:sizy 비율로 그리고 남는 곳은 검게 둡니다(flagp 0x800이 꺼져 있을 때, WideScreen.PrepareDxWnd)
    // 800×600을 16:9로 늘릴 때는 게임은 800×600으로 그리고, DxWnd가 그 그림을 16:9 크기로 늘립니다.
    // 창모드나 늘리기를 켤 때 바꾸는 값의 원본을 dxwnd.ini.esl-window에 적어 두고, 끄면 그 값으로 되돌립니다.
    static class WindowMode {
        static readonly string[] Keys={"coord","posx","posy","sizx","sizy","flag","flagg","flagi"};

        public static void Apply(string gameFolder,Settings s) {
            string ini=Path.Combine(gameFolder,"dxwnd","dxwnd.ini"),saved=ini+".esl-window";
            bool stretch=Stretched(s),custom=s.Windowed||stretch;
            if(custom||s.WideScreen||File.Exists(saved))WideScreen.PrepareDxWnd(gameFolder,!stretch);
            try {
                if(!File.Exists(ini)) { if(custom)Log.Write("창모드: dxwnd.ini가 없어 적용하지 못했습니다."); return; }
                if(!custom&&!File.Exists(saved))return;
                var enc=Encoding.Default;
                string text=File.ReadAllText(ini,enc),before=text,id=TargetId(text);
                if(id==null) { Log.Write("창모드: dxwnd.ini에서 게임 설정을 찾지 못했습니다."); return; }

                var original=File.Exists(saved)?ReadSaved(saved):new Dictionary<string,long>();
                if(original.Count!=Keys.Length) {
                    if(!custom) { Log.Write("창모드: 저장해 둔 원래 설정을 읽지 못해 그대로 둡니다."); return; }
                    original.Clear();
                    foreach(string k in Keys) {
                        var m=Find(text,k,id);
                        if(!m.Success) { Log.Write("창모드: dxwnd.ini에 "+k+" 값이 없어 적용하지 않습니다."); return; }
                        original[k]=long.Parse(m.Groups[1].Value);
                    }
                    var lines=new List<string>(); foreach(string k in Keys)lines.Add(k+"="+original[k]);
                    File.WriteAllLines(saved,lines.ToArray());
                }

                var v=new Dictionary<string,long>(original);
                if(s.Windowed) {
                    var size=ClientSize(s);
                    v["coord"]=1; v["sizx"]=size.Width; v["sizy"]=size.Height;
                    v["flagg"]&=~0x8L; v["flagi"]&=~0x8000L;
                    v["flag"]=s.LockMouse?v["flag"]|0x4:v["flag"]&~0x4L;
                    Log.Write("창모드 "+size.Width+"x"+size.Height);
                }
                if(stretch) {
                    v["flagg"]|=0x10;
                    if(!s.Windowed) { v["coord"]=3; v["sizx"]=1600; v["sizy"]=900; }   // 전체 화면에서는 비율만 쓰입니다
                    Log.Write("800x600 화면을 16:9로 늘림");
                }
                foreach(string k in Keys) {
                    var g=Find(text,k,id).Groups[1];
                    if(g.Success)text=text.Substring(0,g.Index)+v[k]+text.Substring(g.Index+g.Length);
                }
                if(text!=before)File.WriteAllText(ini,text,enc);
                if(!custom) { File.Delete(saved); Log.Write("전체 화면 설정으로 되돌렸습니다."); }
            } catch(Exception ex) { Log.Write("창모드 설정 실패: "+ex.Message); }
        }

        // 고른 배율이 모니터보다 크면 작업 표시줄과 창 테두리를 뺀 크기에 맞춰 비율대로 줄입니다.
        public static Size ClientSize(Settings s) {
            var area=Screen.PrimaryScreen.WorkingArea;
            return Fit(PictureSize(s.WideScreen,Stretched(s),Math.Max(50,Math.Min(400,s.WindowScale))),new Size(area.Width-20,area.Height-44),Stretched(s));
        }
        static Size Fit(Size z,Size max,bool stretch) {
            if(stretch) { int n=Math.Min(z.Width/16,Math.Min(max.Width/16,max.Height/9)); return new Size(n*16,n*9); }
            double k=Math.Min(1,Math.Min(max.Width/(double)z.Width,max.Height/(double)z.Height));
            return new Size((int)(z.Width*k),(int)(z.Height*k));
        }

        public static bool Stretched(Settings s) { return s.Stretch&&!s.WideScreen; }

        // 배율(%)에 맞는 창 안쪽 크기. 늘리기는 높이를 배율에 맞추고, 비율이 정확히 16:9가 되게 16과 9의 배수로 만듭니다.
        public static Size PictureSize(bool wide,bool stretch,int percent) {
            if(stretch&&!wide) { int n=(int)Math.Round(600*percent/900.0); return new Size(n*16,n*9); }
            return new Size((wide?WideScreen.Width:800)*percent/100,WideScreen.Height*percent/100);
        }

        static string TargetId(string text) {
            foreach(Match m in Regex.Matches(text,@"(?im)^path(\d+)=(.*)$")) {
                string p=m.Groups[2].Value.Trim();
                if(p.EndsWith("\\"+AppInfo.GameExe,StringComparison.OrdinalIgnoreCase)||String.Equals(p,AppInfo.GameExe,StringComparison.OrdinalIgnoreCase))return m.Groups[1].Value;
            }
            return null;
        }
        static Match Find(string text,string key,string id) { return Regex.Match(text,@"(?im)^"+key+id+@"=(-?\d+)"); }
        static Dictionary<string,long> ReadSaved(string path) {
            var d=new Dictionary<string,long>();
            foreach(string line in File.ReadAllLines(path)) {
                int i=line.IndexOf('='); long n;
                if(i>0&&Array.IndexOf(Keys,line.Substring(0,i))>=0&&long.TryParse(line.Substring(i+1),out n))d[line.Substring(0,i)]=n;
            }
            return d;
        }
    }
}
