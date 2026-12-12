using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Windows.Forms;

namespace Esl {
    // 재생: 파일과 게임 버전을 확인한 뒤 런처(LauncherContext)에 넘깁니다.
    // 실제 기록·재생은 게임에 주입되는 DLL(native/esl_replay.c)이 합니다.
    public static class ReplayEngine {
        public static bool Available { get { return Launch!=null; } }
        public static Action<IWin32Window,string> Launch;

        public static void Play(IWin32Window owner,ReplayInfo info,string gameFolder) {
            if(!info.Valid) { MessageBox.Show(owner,"재생할 수 없는 파일입니다.\n"+info.Error,"리플레이",MessageBoxButtons.OK,MessageBoxIcon.Warning); return; }
            try { ReplayFile.ReadSections(info.Path); }
            catch(Exception ex) { MessageBox.Show(owner,"리플레이 파일 검증 실패\n"+ex.Message,"리플레이",MessageBoxButtons.OK,MessageBoxIcon.Warning); return; }
            if(gameFolder!=null&&!String.IsNullOrEmpty(info.Meta.GameExeSha256)) {
                string current=ReplayFile.Sha256(Path.Combine(gameFolder,AppInfo.GameExe));
                if(!String.Equals(current,info.Meta.GameExeSha256,StringComparison.OrdinalIgnoreCase)) {
                    MessageBox.Show(owner,"이 리플레이는 다른 버전의 게임 실행 파일로 기록되었습니다.\n같은 ESL 버전에서만 재생할 수 있습니다.","리플레이",MessageBoxButtons.OK,MessageBoxIcon.Warning);
                    return;
                }
            }
            var sections=ReplayFile.ReadSections(info.Path);
            if(!sections.ContainsKey(ReplayFile.TagInitialState)) {
                MessageBox.Show(owner,"시작 상태가 없는 리플레이라 재생할 수 없습니다.","리플레이",MessageBoxButtons.OK,MessageBoxIcon.Warning); return;
            }
            if(Launch!=null)Launch(owner,info.Path);
        }
    }

    public sealed class ReplayListForm : Form {
        readonly Func<string> gameFolder;
        readonly ListView list=new ListView();
        readonly Label info=new Label();
        readonly Button play=new DarkButton(),refresh=new DarkButton(),openFolder=new DarkButton(),delete=new DarkButton(),options=new DarkButton(),close=new DarkButton();
        public event Action SettingsRequested;
        readonly FileSystemWatcher watcher;
        readonly Timer debounce=new Timer{Interval=400};
        string select;
        List<ReplayInfo> items=new List<ReplayInfo>();

        static readonly Color Back=Color.FromArgb(28,24,18),Panel=Color.FromArgb(40,34,26),Gold=Color.FromArgb(214,180,110),Text1=Color.FromArgb(230,220,195);

        public void SelectFile(string path) { select=path; }

        public ReplayListForm(Func<string> gameFolder,string select) {
            this.gameFolder=gameFolder; this.select=select;
            Text="리플레이 목록"; ClientSize=new Size(720,440); MinimumSize=new Size(690,320);
            StartPosition=FormStartPosition.CenterScreen; BackColor=Back; ForeColor=Text1;
            Font=new Font("맑은 고딕",9f); ShowInTaskbar=true;

            list.View=View.Details; list.FullRowSelect=true; list.MultiSelect=false; list.HideSelection=false;
            list.BackColor=Panel; list.ForeColor=Text1; list.BorderStyle=BorderStyle.FixedSingle;
            list.Columns.Add("날짜",130); list.Columns.Add("맵",130); list.Columns.Add("참가자",250); list.Columns.Add("길이",60); list.Columns.Add("파일",120);
            list.Bounds=new Rectangle(12,12,696,330); list.Anchor=AnchorStyles.Top|AnchorStyles.Bottom|AnchorStyles.Left|AnchorStyles.Right;
            list.DoubleClick+=delegate { PlaySelected(); };
            list.SelectedIndexChanged+=delegate { UpdateButtons(); };
            list.KeyDown+=(s,e)=>{ if(e.KeyCode==Keys.Enter)PlaySelected(); else if(e.KeyCode==Keys.Delete)DeleteSelected(); else if(e.KeyCode==Keys.F5)RefreshList(); };

            info.Bounds=new Rectangle(12,348,696,40); info.Anchor=AnchorStyles.Bottom|AnchorStyles.Left|AnchorStyles.Right; info.ForeColor=Color.FromArgb(190,180,150);

            int x=12;
            foreach(var t in new[]{Tuple.Create(play,"재생"),Tuple.Create(refresh,"새로고침"),Tuple.Create(openFolder,"폴더 열기"),Tuple.Create(delete,"삭제"),Tuple.Create(options,"설정")}) {
                Style(t.Item1,t.Item2,new Rectangle(x,396,100,32)); x+=108;
            }
            Style(close,"닫기",new Rectangle(608,396,100,32)); close.Anchor=AnchorStyles.Bottom|AnchorStyles.Right;
            play.Click+=delegate { PlaySelected(); }; refresh.Click+=delegate { RefreshList(); };
            openFolder.Click+=delegate { OpenFolder(); }; delete.Click+=delegate { DeleteSelected(); }; close.Click+=delegate { Close(); };
            options.Click+=delegate { if(SettingsRequested!=null)SettingsRequested(); };
            Controls.AddRange(new Control[]{list,info,play,refresh,openFolder,delete,options,close});
            AcceptButton=play; CancelButton=close;

            Directory.CreateDirectory(ReplayLibrary.UserFolder);
            watcher=new FileSystemWatcher(ReplayLibrary.UserFolder,"*"+AppInfo.ReplayExtension){NotifyFilter=NotifyFilters.FileName|NotifyFilters.LastWrite|NotifyFilters.Size};
            FileSystemEventHandler changed=delegate { try { BeginInvoke((Action)delegate { debounce.Stop(); debounce.Start(); }); } catch {} };
            watcher.Created+=changed; watcher.Deleted+=changed; watcher.Changed+=changed; watcher.Renamed+=(s,e)=>changed(s,e);
            watcher.EnableRaisingEvents=true;
            debounce.Tick+=delegate { debounce.Stop(); RefreshList(); };
            Load+=delegate { RefreshList(); };
        }

        static void Style(Button b,string text,Rectangle r) {
            b.Text=text; b.Bounds=r; b.FlatStyle=FlatStyle.Flat; b.BackColor=Color.FromArgb(36,30,22); b.ForeColor=Gold;
            b.FlatAppearance.BorderColor=Color.FromArgb(150,112,56); b.FlatAppearance.MouseOverBackColor=Color.FromArgb(60,48,32);
            b.Anchor=AnchorStyles.Bottom|AnchorStyles.Left;
        }

        public void RefreshList() {
            string keep=select??(list.SelectedItems.Count>0?((ReplayInfo)list.SelectedItems[0].Tag).Path:null); select=null;
            items=ReplayLibrary.Scan(gameFolder());
            if(keep!=null&&File.Exists(keep)&&!items.Any(i=>String.Equals(i.Path,Path.GetFullPath(keep),StringComparison.OrdinalIgnoreCase)))items.Insert(0,ReplayLibrary.Describe(Path.GetFullPath(keep)));
            list.BeginUpdate(); list.Items.Clear();
            foreach(var r in items) {
                var it=new ListViewItem(new[]{r.When.ToString("yyyy-MM-dd HH:mm"),r.MapText,r.Valid?r.PlayersText:"(손상됨) "+r.Error,r.DurationText,Path.GetFileName(r.Path)}){Tag=r};
                if(!r.Valid)it.ForeColor=Color.FromArgb(200,110,90);
                list.Items.Add(it);
                if(keep!=null&&String.Equals(r.Path,Path.GetFullPath(keep),StringComparison.OrdinalIgnoreCase)) { it.Selected=true; it.EnsureVisible(); }
            }
            list.EndUpdate();
            string folders=String.Join(" · ",ReplayLibrary.Folders(gameFolder()).ToArray());
            info.Text="저장된 리플레이 "+items.Count+"개   ("+folders+")"+"\n전투는 자동으로 녹화되어 이 목록에 추가됩니다. 재생은 게임 메인 메뉴에서 시작됩니다.";
            UpdateButtons();
        }

        ReplayInfo Selected { get { return list.SelectedItems.Count>0?(ReplayInfo)list.SelectedItems[0].Tag:null; } }
        void UpdateButtons() { var s=Selected; play.Enabled=s!=null&&s.Valid; delete.Enabled=s!=null; }

        void PlaySelected() { var s=Selected; if(s!=null)ReplayEngine.Play(this,s,gameFolder()); }

        void OpenFolder() {
            var s=Selected; string target=s!=null?s.Path:ReplayLibrary.UserFolder;
            try { Process.Start("explorer.exe",s!=null?"/select,\""+target+"\"":"\""+target+"\""); } catch {}
        }

        void DeleteSelected() {
            var s=Selected; if(s==null)return;
            if(MessageBox.Show(this,Path.GetFileName(s.Path)+"\n\n이 리플레이를 휴지통으로 보낼까요?","리플레이 삭제",MessageBoxButtons.YesNo,MessageBoxIcon.Question)!=DialogResult.Yes)return;
            try { Microsoft.VisualBasic.FileIO.FileSystem.DeleteFile(s.Path,Microsoft.VisualBasic.FileIO.UIOption.OnlyErrorDialogs,Microsoft.VisualBasic.FileIO.RecycleOption.SendToRecycleBin); }
            catch(Exception ex) { MessageBox.Show(this,"삭제하지 못했습니다.\n"+ex.Message); }
            RefreshList();
        }

        protected override void Dispose(bool disposing) { if(disposing) { watcher.Dispose(); debounce.Dispose(); } base.Dispose(disposing); }
    }
}
