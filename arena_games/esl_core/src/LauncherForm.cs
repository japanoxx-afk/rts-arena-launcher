using System;
using System.Diagnostics;
using System.Drawing;
using System.Windows.Forms;

namespace Esl {
    // 어두운 배경에서 비활성 버튼 글자가 검게 묻히지 않도록 직접 그립니다.
    sealed class DarkButton : Button {
        protected override void OnPaint(PaintEventArgs e) {
            base.OnPaint(e);
            if(Enabled)return;
            var r=ClientRectangle; r.Inflate(-3,-3);
            using(var b=new SolidBrush(BackColor))e.Graphics.FillRectangle(b,r);
            TextRenderer.DrawText(e.Graphics,Text,Font,r,Color.FromArgb(125,110,80),TextFormatFlags.HorizontalCenter|TextFormatFlags.VerticalCenter);
        }
    }

    // 런처 창: 옵션을 고르고 '게임 시작'을 누르면 게임이 실행됩니다. 옵션은 바꾸는 즉시 저장됩니다.
    public sealed class LauncherForm : Form {
        static readonly Color Back=Color.FromArgb(28,24,18),Gold=Color.FromArgb(214,180,110),Text1=Color.FromArgb(230,220,195),Dim=Color.FromArgb(190,180,150);
        static readonly int[] Speeds={100,200,400,800},Scales={100,150,200,250,300};
        readonly RadioButton normal=new RadioButton(),stretch=new RadioButton(),wide=new RadioButton(),full=new RadioButton(),windowed=new RadioButton(),arena=new RadioButton(),chungmu=new RadioButton();
        readonly CheckBox intro=new CheckBox(),lockMouse=new CheckBox(),record=new CheckBox(),hero=new CheckBox(),music=new CheckBox(),autoUpdate=new CheckBox();
        readonly ComboBox speed=new ComboBox(),scale=new ComboBox();
        readonly TextBox folder=new TextBox();
        readonly Label status=new Label();
        readonly Button start=new DarkButton(),replays=new DarkButton(),change=new DarkButton(),update=new DarkButton(),history=new DarkButton(),site=new DarkButton(),report=new DarkButton();
        readonly Panel modes=new Panel(),servers=new Panel();
        bool gameRunning,busy,filling;

        public event Action StartRequested,ReplaysRequested,FolderRequested,UpdateRequested,ReportRequested;

        public LauncherForm(Settings settings) {
            Text="ESL 런처 "+PatchNotes.CurrentLabel; ClientSize=new Size(480,706);
            FormBorderStyle=FormBorderStyle.FixedSingle; MaximizeBox=false; StartPosition=FormStartPosition.CenterScreen;
            BackColor=Back; ForeColor=Text1; Font=new Font("맑은 고딕",9f);

            Controls.Add(new Label{Text="임진록2+ 조선의 반격 ESL",Bounds=new Rectangle(18,14,296,32),ForeColor=Gold,Font=new Font("맑은 고딕",15f,FontStyle.Bold)});

            Style(site,"조선의반격 전적사이트",new Rectangle(318,16,144,30));

            Title("화면 크기 (해상도)",60);
            Option(normal,"기본  800×600 (4:3)",86,!settings.WideScreen&&!settings.Stretch);
            Option(stretch,"기본 늘리기  800×600을 16:9로 늘려 표시",112,settings.Stretch&&!settings.WideScreen);
            Option(wide,"와이드  1024×600 (16:9에 가까움)",138,settings.WideScreen);

            // 라디오 버튼은 같은 부모 안에서 하나만 선택되므로 화면 방식은 따로 묶습니다.
            Title("화면 방식",174);
            modes.Bounds=new Rectangle(0,198,480,54); Controls.Add(modes);
            Option(full,"전체 화면",2,!settings.Windowed,modes);
            Option(windowed,"창모드",28,settings.Windowed,modes); windowed.Width=76;
            scale.DropDownStyle=ComboBoxStyle.DropDownList; scale.Bounds=new Rectangle(112,27,150,24); modes.Controls.Add(scale);
            FillScales(); scale.SelectedIndex=Math.Max(0,Array.IndexOf(Scales,settings.WindowScale));
            Option(lockMouse,"마우스를 창 안에 가두기 (Alt+Tab으로 빠져나감)",252,settings.LockMouse);

            Title("대전 서버",288);
            servers.Bounds=new Rectangle(0,312,480,28); Controls.Add(servers);
            bool original=settings.MatchServer!=Settings.RtsArena;
            Option(chungmu,"충무공넷 (기존 프리배틀넷)",2,original,servers); chungmu.Width=220;
            Option(arena,"rtsarena",2,!original,servers); arena.Left=260; arena.Width=110;

            Title("게임",350);
            Option(intro,"인트로 영상 건너뛰기",376,settings.SkipIntro);
            Option(record,"전투 자동 녹화",402,settings.RecordReplays);
            Option(hero,"장수 프로필 표시 (왼쪽 위 초상화, 체력·마나)",428,settings.HeroProfile);
            Option(music,"배경음악 (게임 설정의 배경음악을 켜고 시작)",454,settings.Music);
            Controls.Add(new Label{Text="리플레이 시작 배속",Bounds=new Rectangle(30,485,130,20)});
            speed.DropDownStyle=ComboBoxStyle.DropDownList; speed.Bounds=new Rectangle(164,482,80,24);
            foreach(int v in Speeds)speed.Items.Add((v/100)+"배");
            speed.SelectedIndex=Math.Max(0,Array.IndexOf(Speeds,settings.ReplaySpeed)); Controls.Add(speed);

            Title("게임 폴더",522);
            folder.Bounds=new Rectangle(30,549,344,23); folder.ReadOnly=true; folder.BackColor=Color.FromArgb(40,34,26); folder.ForeColor=Text1; folder.BorderStyle=BorderStyle.FixedSingle; folder.TabStop=false; Controls.Add(folder);
            Style(change,"변경",new Rectangle(382,547,80,27));

            Option(autoUpdate,"자동으로 업데이트 확인",586,settings.AutoUpdate); autoUpdate.Width=190;
            Style(report,"에러리포트",new Rectangle(226,584,90,27));
            Style(history,"업데이트 내역 보기",new Rectangle(140,650,134,40));
            Style(update,"지금 업데이트 확인",new Rectangle(322,584,140,27));

            status.Bounds=new Rectangle(18,622,444,20); status.ForeColor=Dim; status.AutoEllipsis=true; Controls.Add(status);
            Style(replays,"리플레이 목록",new Rectangle(18,650,114,40));
            Style(start,"게임 시작",new Rectangle(282,650,180,40)); start.Font=new Font("맑은 고딕",12f,FontStyle.Bold);
            AcceptButton=start;

            EventHandler save=delegate {
                if(filling)return;
                settings.Windowed=windowed.Checked; settings.WindowScale=Scales[scale.SelectedIndex]; settings.LockMouse=lockMouse.Checked;
                scale.Enabled=lockMouse.Enabled=windowed.Checked;
                settings.WideScreen=wide.Checked; settings.Stretch=stretch.Checked; settings.SkipIntro=intro.Checked; settings.RecordReplays=record.Checked; settings.HeroProfile=hero.Checked; settings.Music=music.Checked;
                settings.MatchServer=chungmu.Checked?Settings.Chungmugong:Settings.RtsArena;
                settings.AutoUpdate=autoUpdate.Checked; settings.ReplaySpeed=Speeds[speed.SelectedIndex]; settings.Save();
                if(gameRunning)SetStatus("바꾼 설정은 게임을 껐다가 다시 켜면 적용됩니다.");
            };
            scale.Enabled=lockMouse.Enabled=settings.Windowed;
            EventHandler sizes=delegate { filling=true; int i=scale.SelectedIndex; FillScales(); scale.SelectedIndex=i; filling=false; };
            wide.CheckedChanged+=sizes; stretch.CheckedChanged+=sizes;
            windowed.CheckedChanged+=save; chungmu.CheckedChanged+=save; scale.SelectedIndexChanged+=save; lockMouse.CheckedChanged+=save;
            wide.CheckedChanged+=save; stretch.CheckedChanged+=save; intro.CheckedChanged+=save; record.CheckedChanged+=save; hero.CheckedChanged+=save; music.CheckedChanged+=save; autoUpdate.CheckedChanged+=save; speed.SelectedIndexChanged+=save;
            start.Click+=delegate { if(StartRequested!=null)StartRequested(); };
            replays.Click+=delegate { if(ReplaysRequested!=null)ReplaysRequested(); };
            change.Click+=delegate { if(FolderRequested!=null)FolderRequested(); };
            update.Click+=delegate { if(UpdateRequested!=null)UpdateRequested(); };
            report.Click+=delegate { if(ReportRequested!=null)ReportRequested(); };
            history.Click+=delegate { using(var f=new PatchNotesForm(Icon)){ f.TopMost=TopMost; f.ShowDialog(this); } };
            site.Click+=delegate {
                string url=ArenaUpload.PublicSite+"/esl/";
                try { Process.Start(new ProcessStartInfo(url){UseShellExecute=true}); }
                catch(Exception ex) { Log.Write("전적 사이트 열기 실패: "+ex.Message); SetStatus("브라우저를 열지 못했습니다: "+url); }
            };
            Shown+=delegate { start.Focus(); };
        }

        public void SetStatus(string s) { status.Text=s; }
        public void SetFolder(string path) { folder.Text=path??"게임 폴더를 찾지 못했습니다. '변경'을 눌러 선택하세요."; }
        public void SetState(bool gameRunning,bool busy) { this.gameRunning=gameRunning; this.busy=busy; ApplyState(); }
        void ApplyState() {
            start.Enabled=!gameRunning&&!busy; start.Text=gameRunning?"게임 실행 중":"게임 시작";
            update.Enabled=change.Enabled=!gameRunning&&!busy;
        }

        void Title(string text,int y) {
            Controls.Add(new Label{Text=text,Bounds=new Rectangle(18,y,300,22),ForeColor=Gold,Font=new Font("맑은 고딕",10f,FontStyle.Bold)});
        }
        void FillScales() {
            scale.Items.Clear();
            foreach(int v in Scales) { var z=WindowMode.PictureSize(wide.Checked,stretch.Checked,v); scale.Items.Add((v/100.0).ToString("0.#")+"배 ("+z.Width+"×"+z.Height+")"); }
        }
        void Option(ButtonBase b,string text,int y,bool on,Control parent=null) {
            b.Text=text; b.Bounds=new Rectangle(30,y,420,24); (parent??this).Controls.Add(b);
            var r=b as RadioButton; if(r!=null)r.Checked=on; else ((CheckBox)b).Checked=on;
        }
        void Style(Button b,string text,Rectangle r) {
            b.Text=text; b.Bounds=r; b.FlatStyle=FlatStyle.Flat; b.BackColor=Color.FromArgb(36,30,22); b.ForeColor=Gold;
            b.FlatAppearance.BorderColor=Color.FromArgb(150,112,56); b.FlatAppearance.MouseOverBackColor=Color.FromArgb(60,48,32); Controls.Add(b);
        }
    }
}
