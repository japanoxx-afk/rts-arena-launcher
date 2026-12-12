using System;
using System.Drawing;
using System.IO;
using System.Reflection;
using System.Text;
using System.Text.RegularExpressions;
using System.Windows.Forms;

namespace Esl {
    // 업데이트 내역. PATCHNOTES.md를 실행 파일에 넣어 두고 읽습니다. 제목 형식: "## 0.5.5 (2026-12-12)".
    static class PatchNotes {
        static string text;
        public static string Text {
            get {
                if(text!=null)return text;
                try {
                    using(var s=Assembly.GetExecutingAssembly().GetManifestResourceStream("Esl.PatchNotes"))
                    using(var r=new StreamReader(s,Encoding.UTF8))text=r.ReadToEnd().Replace("\r\n","\n");
                } catch(Exception ex) { Log.Write("업데이트 내역 읽기 실패: "+ex.Message); text=""; }
                return text;
            }
        }
        // 버전의 날짜. 없으면 null
        public static string DateOf(string notes,string version) {
            var m=Regex.Match(notes??"",@"(?m)^##\s+"+Regex.Escape(version)+@"\s+\((\d{4}-\d{2}-\d{2})\)");
            return m.Success?m.Groups[1].Value:null;
        }
        // "0.5.5 (2026-12-12)"
        public static string Label(string notes,string version) { string d=DateOf(notes,version); return d==null?version:version+" ("+d+")"; }
        public static string CurrentLabel { get { return Label(Text,AppInfo.Version); } }
    }

    sealed class PatchNotesForm : Form {
        static readonly Color Back=Color.FromArgb(28,24,18),Gold=Color.FromArgb(214,180,110),Text1=Color.FromArgb(230,220,195);

        public PatchNotesForm(Icon icon) {
            Text="업데이트 내역"; ClientSize=new Size(600,520); MinimumSize=new Size(400,300);
            StartPosition=FormStartPosition.CenterParent; ShowInTaskbar=false; MinimizeBox=false; KeyPreview=true;
            BackColor=Back; Font=new Font("맑은 고딕",9.5f); Padding=new Padding(16,12,4,12);
            if(icon!=null)Icon=icon;
            var box=new RichTextBox{Dock=DockStyle.Fill,ReadOnly=true,BorderStyle=BorderStyle.None,BackColor=Back,ForeColor=Text1,Font=Font,DetectUrls=false,TabStop=false,ScrollBars=RichTextBoxScrollBars.Vertical};
            Controls.Add(box);
            KeyDown+=(s,e)=>{ if(e.KeyCode==Keys.Escape)Close(); };
            Fill(box);
        }

        void Fill(RichTextBox box) {
            if(PatchNotes.Text=="") { box.Text="업데이트 내역을 읽지 못했습니다."; return; }
            using(var title=new Font("맑은 고딕",12f,FontStyle.Bold))using(var bold=new Font(Font,FontStyle.Bold)) {
                foreach(string raw in PatchNotes.Text.TrimEnd().Split('\n')) {
                    string line=raw.Replace("`","");
                    if(line.StartsWith("## ")) {
                        string version=line.Substring(3);
                        bool current=version==AppInfo.Version||version.StartsWith(AppInfo.Version+" ");
                        Add(box,"v"+version+(current?"  · 지금 버전":""),title,Gold);
                    } else {
                        var m=Regex.Match(line,@"^(\s*)- ");
                        if(m.Success)line=m.Groups[1].Value+"•  "+line.Substring(m.Length);
                        string[] parts=line.Split(new[]{"**"},StringSplitOptions.None);   // 홀수 번째가 굵은 글자
                        for(int i=0;i<parts.Length;i++)Add(box,parts[i],i%2==1?bold:Font,Text1);
                    }
                    Add(box,"\n",Font,Text1);
                }
            }
            box.Select(0,0);
        }
        static void Add(RichTextBox box,string s,Font font,Color color) {
            if(s=="")return;
            box.Select(box.TextLength,0); box.SelectionFont=font; box.SelectionColor=color; box.SelectedText=s;
        }
    }
}
