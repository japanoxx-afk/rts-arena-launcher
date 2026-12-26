using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Linq;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace Esl {
    // 에러리포트 창: 문제 종류와 설명을 적고, 보낼 내용을 확인한 뒤 전적 사이트 rtsarena로 보냅니다. 보내면 같은 창에 리포트 번호가 나옵니다.
    public sealed class ReportForm : Form {
        static readonly Color Back=Color.FromArgb(28,24,18),Field=Color.FromArgb(40,34,26),Gold=Color.FromArgb(214,180,110),Text1=Color.FromArgb(230,220,195),Dim=Color.FromArgb(190,180,150);
        readonly ReportSource source; readonly ReportError error;
        readonly ComboBox kind=new ComboBox(),replay=new ComboBox();
        readonly TextBox text=new TextBox();
        readonly Label status=new Label();
        readonly Button send=new DarkButton(),preview=new DarkButton(),close=new DarkButton();
        readonly List<ReplayInfo> replays;
        bool busy; ReportSent sent;

        public ReportForm(ReportSource source,ReportError error,Icon icon) {
            this.source=source; this.error=error; if(icon!=null)Icon=icon;
            Text="에러리포트 보내기"; ClientSize=new Size(480,452);
            FormBorderStyle=FormBorderStyle.FixedDialog; MaximizeBox=MinimizeBox=false; ShowInTaskbar=false; StartPosition=FormStartPosition.CenterScreen;
            BackColor=Back; ForeColor=Text1; Font=new Font("맑은 고딕",9f);
            try { replays=ReplayLibrary.Scan(source.GameFolder).Take(10).ToList(); } catch(Exception ex) { Log.Write("리플레이 목록 읽기 실패: "+ex.Message); replays=new List<ReplayInfo>(); }

            Line("전적 사이트 rtsarena로 문제 내용을 보냅니다.",14,Gold,true);
            Line("PC 사양, 윈도우 버전, 백신 이름, 게임 파일과 설정, 최근 기록이 함께 갑니다. 폴더 경로에 윈도우 사용자 이름이 들어갈 수 있습니다.",40,Dim,false,36);
            Line(error==null?"":"함께 보낼 오류: "+error.Title+" "+(error.Message??"").Replace("\n"," "),80,Text1,false,36);

            Line("어떤 문제인가요?",122,Dim,false); Combo(kind,142); kind.Items.AddRange(ErrorReport.KindNames); 
            Line("첨부할 리플레이",174,Dim,false); Combo(replay,194); replay.Items.Add("첨부 안 함");
            foreach(var r in replays)replay.Items.Add(r.When.ToString("MM-dd HH:mm")+"  "+r.MapText+"  "+r.PlayersText);
            replay.SelectedIndex=0;
            // 경기 중 문제는 가장 최근 경기를 기본으로 붙입니다.
            kind.SelectedIndexChanged+=delegate { replay.SelectedIndex=ErrorReport.Kinds[kind.SelectedIndex]=="desync"&&replays.Count>0?1:0; };
            kind.SelectedIndex=error==null?3:Array.IndexOf(ErrorReport.Kinds,error.Kind);
            Line("어떤 상황이었는지 적어 주세요",226,Dim,false);
            text.Bounds=new Rectangle(18,246,444,110); text.Multiline=true; text.AcceptsReturn=true; text.ScrollBars=ScrollBars.Vertical; text.MaxLength=4000;
            text.BackColor=Field; text.ForeColor=Text1; text.BorderStyle=BorderStyle.FixedSingle; Controls.Add(text);
            status.Bounds=new Rectangle(18,362,444,36); status.ForeColor=Dim; Controls.Add(status);
            Style(preview,"보낼 내용 보기",18,120); Style(close,"닫기",260,80); Style(send,"보내기",348,114);
            close.DialogResult=DialogResult.Cancel; CancelButton=close;
            preview.Click+=delegate { if(sent!=null)Copy(sent.Share,"분석 링크를 복사했습니다. 3일 동안 열리며, 공개된 곳에는 올리지 마세요."); else ShowPreview(); };
            send.Click+=delegate { if(sent!=null)Copy(sent.Id,"리포트 번호를 복사했습니다: "+sent.Id); else SendReport(); };
            FormClosing+=(s,e)=>{ if(busy)e.Cancel=true; };
            Shown+=delegate { text.Focus(); };
        }

        Task<Dictionary<string,object>> Build() {
            string k=ErrorReport.Kinds[kind.SelectedIndex],d=text.Text,r=replay.SelectedIndex>0?replays[replay.SelectedIndex-1].Path:null;
            return Task.Factory.StartNew(()=>ErrorReport.Build(source,k,d,error,r));
        }
        void Busy(bool on,string s) { busy=on; status.Text=s; kind.Enabled=replay.Enabled=text.Enabled=send.Enabled=preview.Enabled=close.Enabled=!on; }

        async void ShowPreview() {
            Busy(true,"보낼 내용을 모으는 중입니다…"); string body;
            try { body=ErrorReport.Preview(await Build()); } catch(Exception ex) { Busy(false,"내용을 모으지 못했습니다: "+ex.Message); return; }
            Busy(false,"");
            using(var f=new Form{Text="보낼 내용",ClientSize=new Size(760,560),StartPosition=FormStartPosition.CenterParent,ShowInTaskbar=false,MinimizeBox=false,Icon=Icon,BackColor=Back,TopMost=TopMost}) {
                var box=new TextBox{Dock=DockStyle.Fill,Multiline=true,ReadOnly=true,ScrollBars=ScrollBars.Both,WordWrap=false,MaxLength=0,BackColor=Field,ForeColor=Text1,Font=Font,Text=body};
                f.Controls.Add(box); f.Shown+=delegate { box.Select(0,0); };
                f.ShowDialog(this);
            }
        }

        async void SendReport() {
            Busy(true,"진단 내용을 모아 보내는 중입니다…"); Dictionary<string,object> report=null; string failed=null;
            try { report=await Build(); sent=await Task.Factory.StartNew(()=>ErrorReport.Send(report,ErrorReport.Url)); }
            catch(Exception ex) { failed=ex.Message; Log.Write("에러리포트 전송 실패: "+ex); }
            if(failed!=null) {
                Busy(false,failed);
                try { if(report!=null) { string path=ErrorReport.Save(report); MessageBox.Show(this,failed+"\n\n리포트를 파일로 저장했습니다. 이 파일을 카톡오픈방 등으로 전해 주세요.\n"+path,"에러리포트",MessageBoxButtons.OK,MessageBoxIcon.Warning); } }
                catch(Exception ex) { Log.Write("에러리포트 저장 실패: "+ex.Message); }
                return;
            }
            Busy(false,"에러리포트를 보냈습니다. 리포트 번호: "+sent.Id); status.ForeColor=Gold;
            kind.Enabled=replay.Enabled=text.Enabled=false;
            send.Text="번호 복사"; preview.Text="분석 링크 복사"; preview.Visible=sent.Share!="";
        }

        void Copy(string s,string done) {
            try { Clipboard.SetText(s); status.Text=done; }
            catch(System.Runtime.InteropServices.ExternalException) { status.Text="복사하지 못했습니다. 리포트 번호: "+sent.Id; }
        }

        void Line(string s,int y,Color c,bool title,int h=20) {
            Controls.Add(new Label{Text=s,Bounds=new Rectangle(18,y,444,h),ForeColor=c,AutoEllipsis=true,Font=title?new Font("맑은 고딕",10f,FontStyle.Bold):Font});
        }
        void Combo(ComboBox b,int y) { b.DropDownStyle=ComboBoxStyle.DropDownList; b.Bounds=new Rectangle(18,y,444,24); Controls.Add(b); }
        void Style(Button b,string s,int x,int w) {
            b.Text=s; b.Bounds=new Rectangle(x,404,w,34); b.FlatStyle=FlatStyle.Flat; b.BackColor=Color.FromArgb(36,30,22); b.ForeColor=Gold;
            b.FlatAppearance.BorderColor=Color.FromArgb(150,112,56); b.FlatAppearance.MouseOverBackColor=Color.FromArgb(60,48,32); Controls.Add(b);
        }
    }
}
