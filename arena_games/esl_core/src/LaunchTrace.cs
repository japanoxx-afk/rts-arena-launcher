using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;

namespace Esl {
    // 게임이 메인 메뉴에 오기 전에 끝났을 때 던집니다. 근거는 Trace에 있습니다.
    public sealed class GameExitedException : IOException {
        public readonly LaunchTrace Trace;
        public GameExitedException(LaunchTrace trace):base(trace.Reason()) { Trace=trace; }
    }

    // 게임을 한 번 실행하는 동안 본 것: 단계별 시각, 종료 코드, 마지막 상태, 불러온 모듈, 같은 계열 프로그램. 에러리포트에 그대로 들어갑니다.
    public sealed class LaunchTrace {
        public readonly DateTime Started=DateTime.Now;
        readonly Stopwatch clock=Stopwatch.StartNew();
        public string GameFolder="",CompatLayer,CoreError;
        public int Pid;
        public long LoaderMs=-1,TitleMs=-1,ExitMs=-1;
        public uint? ExitCode;
        public int State=-1;                 // 게임 상태(0x4ED818). 시작 값 0x28에서 바뀌지 않았으면 게임이 화면 처리를 시작하기 전에 끝난 것입니다
        public bool HeldBefore,HeldAfter;
        public List<OtherGame> OthersBefore=new List<OtherGame>(),OthersAfter=new List<OtherGame>();
        public List<string> Modules=new List<string>();
        public const int FirstState=0x28;
        public long Now { get { return clock.ElapsedMilliseconds; } }

        // 게임이 끝난 직후에 부릅니다.
        public void Exited(uint? code) {
            ExitMs=Now; ExitCode=code;
            CoreError=ReadCoreError(GameFolder,Pid);
            HeldAfter=GameInstance.Held(); OthersAfter=GameInstance.Others(Pid);
        }

        // 화면 처리를 시작하기 전에 종료 코드 0: 같은 이름의 공유 메모리가 있어 스스로 끝난 모습입니다.
        public bool SelfExit { get { return ExitCode==0&&CoreError==null&&(State<0||State==FirstState)&&ExitMs>=0&&ExitMs<10000; } }
        // 화면이 나온 뒤 오류 없이 끝남: 인트로나 불러오는 화면에서 사용자가 게임을 닫은 것입니다.
        public bool ClosedByUser { get { return ExitCode==0&&CoreError==null&&!SelfExit; } }

        // 사용자에게 보일 까닭. 확실하지 않으면 확실하지 않다고 적습니다.
        public string Reason() {
            if(CoreError!=null)return "게임의 ESL 모드가 시작을 멈췄습니다.\n"+CoreError;
            if(ExitCode==null)return "게임이 바로 종료되었습니다. (종료 코드를 읽지 못함)";
            uint c=ExitCode.Value;
            if(SelfExit) {
                var others=OthersAfter.Count>0?OthersAfter:OthersBefore;
                if(HeldAfter||HeldBefore)
                    return others.Count>0?"같은 계열 프로그램이 이미 켜져 있어 게임이 스스로 종료되었습니다: "+GameInstance.Labels(others)
                        :"게임이 이미 켜져 있다는 표시가 윈도우에 남아 있어 게임이 스스로 종료되었습니다. PC를 다시 시작하면 지워집니다.";
            }
            string meaning=Meaning(c);
            return "게임이 바로 종료되었습니다. (종료 코드 "+Code(c)+(meaning==""?"":" · "+meaning)+")";
        }

        public static string Code(uint c) { return c<0x10000?c.ToString():"0x"+c.ToString("X8"); }
        public static string Meaning(uint c) {
            switch(c) {
                case 0: return "오류 없이 스스로 종료";
                case 1: return "다른 프로그램이 끝냈을 수 있음";
                case 0xEE: return "ESL 모드 초기화 실패";
                case 0xEF: return "ESL 모드 초기화 중 오류";
                case 0xE501: return "ESL 모드 실행 확인 실패";
                case 0xC0000005: return "잘못된 메모리 접근";
                case 0xC000007B: return "맞지 않는 DLL";
                case 0xC0000135: return "필요한 DLL이 없음";
                case 0xC0000138: case 0xC0000139: return "DLL 버전이 맞지 않음";
                case 0xC0000142: return "DLL 초기화 실패";
                case 0xC0000022: return "접근이 거부됨";
                case 0xC0000409: return "프로그램 내부 오류";
                case 0xC0000428: return "서명 확인에 막힘";
            }
            return "";
        }

        // ESL 코어([ESL]Syw2plus.dll)는 시작에 실패하면 게임 폴더의 ESL_error.log에 "pid=N owner=8 error=…" 한 줄을 남기고 안내 없이 끝납니다.
        public static string ReadCoreError(string gameFolder,int pid) {
            string found=null,mark="pid="+pid+" ";
            foreach(string line in ReportText.Tail(Path.Combine(gameFolder,"ESL_error.log"),16*1024).Split('\n'))
                if(line.StartsWith(mark,StringComparison.Ordinal)) { int at=line.IndexOf("error=",StringComparison.Ordinal); found=(at>=0?line.Substring(at+6):line).Trim(); }
            return found;
        }

        public string Text() {
            var b=new StringBuilder();
            b.AppendLine("실행 시각: "+Started.ToString("yyyy-MM-dd HH:mm:ss")+" · pid "+Pid);
            b.AppendLine("ESL DLL 로드 확인: "+Ms(LoaderMs)+" · 메인 메뉴: "+Ms(TitleMs)+" · 종료: "+Ms(ExitMs));
            b.AppendLine("종료 코드: "+(ExitCode==null?"-":Code(ExitCode.Value)+" (0x"+ExitCode.Value.ToString("X8")+") "+Meaning(ExitCode.Value)));
            b.AppendLine("마지막 게임 상태: "+(State<0?"읽지 못함":"0x"+State.ToString("X")+(State==FirstState?" (시작 값 그대로)":"")));
            b.AppendLine("ESL 모드 오류(ESL_error.log): "+(CoreError??"없음"));
            b.AppendLine("이미 켜져 있다는 표시(공유 메모리 '조선의반격'): 실행 전 "+(HeldBefore?"있음":"없음")+", 종료 뒤 "+(HeldAfter?"있음":"없음"));
            b.AppendLine("같은 계열 프로그램, 실행 전: "+List(OthersBefore));
            b.AppendLine("같은 계열 프로그램, 종료 뒤: "+List(OthersAfter));
            b.AppendLine("런처에 걸린 호환성 설정(__COMPAT_LAYER, 게임에는 넘기지 않음): "+(String.IsNullOrEmpty(CompatLayer)?"없음":CompatLayer));
            if(ExitMs>=0)b.AppendLine("판단: "+(ClosedByUser?"화면이 나온 뒤 오류 없이 끝남":Reason()));
            b.AppendLine("게임이 불러온 모듈 ("+Modules.Count+"):");
            foreach(string m in Modules)b.AppendLine("  "+m);
            return b.ToString();
        }
        static string Ms(long v) { return v<0?"-":v+"ms"; }
        static string List(List<OtherGame> g) { return g.Count==0?"없음":String.Join(" / ",g.Select(x=>x.Label+" pid "+x.Pid+" "+x.Path).ToArray()); }
    }
}
