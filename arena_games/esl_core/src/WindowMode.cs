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
    // 창모드를 켤 때 바꾸는 값의 원본을 dxwnd.ini.esl-window에 적어 두고, 끄면 그 값으로 되돌립니다.
    static class WindowMode {
        static readonly string[] Keys={"coord","posx","posy","sizx","sizy","flag","flagg","flagi"};

        public static void Apply(string gameFolder,Settings s) {
            string ini=Path.Combine(gameFolder,"dxwnd","dxwnd.ini"),saved=ini+".esl-window";
            try {
                if(!File.Exists(ini)) { if(s.Windowed)Log.Write("창모드: dxwnd.ini가 없어 적용하지 못했습니다."); return; }
                if(!s.Windowed&&!File.Exists(saved))return;
                var enc=Encoding.Default;
                string text=File.ReadAllText(ini,enc),before=text,id=TargetId(text);
                if(id==null) { Log.Write("창모드: dxwnd.ini에서 게임 설정을 찾지 못했습니다."); return; }

                var original=File.Exists(saved)?ReadSaved(saved):new Dictionary<string,long>();
                if(original.Count!=Keys.Length) {
                    if(!s.Windowed) { Log.Write("창모드: 저장해 둔 원래 설정을 읽지 못해 그대로 둡니다."); return; }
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
                foreach(string k in Keys) {
                    var g=Find(text,k,id).Groups[1];
                    if(g.Success)text=text.Substring(0,g.Index)+v[k]+text.Substring(g.Index+g.Length);
                }
                if(text!=before)File.WriteAllText(ini,text,enc);
                if(!s.Windowed) { File.Delete(saved); Log.Write("전체 화면 설정으로 되돌렸습니다."); }
            } catch(Exception ex) { Log.Write("창모드 설정 실패: "+ex.Message); }
        }

        // 고른 배율이 모니터보다 크면 작업 표시줄과 창 테두리를 뺀 크기에 맞춰 비율대로 줄입니다.
        public static Size ClientSize(Settings s) {
            int w=s.WideScreen?WideScreen.Width:800,h=600;
            var area=Screen.PrimaryScreen.WorkingArea;
            double k=Math.Max(50,Math.Min(400,s.WindowScale))/100.0;
            k=Math.Min(k,Math.Min((area.Width-20)/(double)w,(area.Height-44)/(double)h));
            return new Size((int)(w*k),(int)(h*k));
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
