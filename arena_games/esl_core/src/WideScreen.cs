using System;
using System.ComponentModel;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;

namespace Esl {
    // 와이드 화면(1024×600). 게임은 원래 800×600이며, 화면 크기는 0x464BF0이 모드 번호(0x41B4DA의 push 3)로
    // 표 0x464B68에서 고릅니다. 모드 3(800×600)과 4(1024×768, SYW2X 뷰포트 확장이 831×624로 바꿔 씀)를
    // 모드 5 자리(0x464550, 원래 1280×1024)로 보내고 그 크기를 1024×600으로 바꿉니다. 게임 파일은 바꾸지 않습니다.
    // 높이는 600을 유지합니다: 메인 메뉴 등 800×600 전체 그림이 576 높이를 넘어 그려져 게임이 종료되기 때문입니다.
    // 지형 버퍼(832×512)는 메인 메뉴 뒤 주입되는 DLL(native/esl_wide.c)이 1024×608로 옮기고, 하단 패널도 거기서 가운데로 옮깁니다.
    static class WideScreen {
        public const int Width=1024,Height=600;
        const int ModeTable=0x464B68,ModeEntry=0x464550,EntryW=0x464553,EntryH=0x46455A;
        static readonly int[] TableOld={0x464502,0x464529};   // 모드 3, 4
        const int OldW=0x500,OldH=0x400;

        public static void PatchDisplayMode(IntPtr h) {
            var table=Read(h,ModeTable+8,8);
            for(int i=0;i<2;i++) if(BitConverter.ToInt32(table,i*4)!=TableOld[i]&&BitConverter.ToInt32(table,i*4)!=ModeEntry) { Log.Write("화면 모드 표가 예상과 달라 와이드 화면을 적용하지 않습니다."); return; }
            var code=Read(h,ModeEntry,17);
            // c7 46 04 <w>  c7 46 08 <h>  (0x464550)
            if(code[0]!=0xC7||code[1]!=0x46||code[2]!=0x04||code[7]!=0xC7||code[8]!=0x46||code[9]!=0x08||
               BitConverter.ToInt32(code,3)!=OldW||BitConverter.ToInt32(code,10)!=OldH) { Log.Write("화면 크기 코드가 예상과 달라 와이드 화면을 적용하지 않습니다."); return; }
            Write(h,EntryW,BitConverter.GetBytes(Width));
            Write(h,EntryH,BitConverter.GetBytes(Height));
            var t=new byte[8]; BitConverter.GetBytes(ModeEntry).CopyTo(t,0); BitConverter.GetBytes(ModeEntry).CopyTo(t,4);
            Write(h,ModeTable+8,t);
            Log.Write("와이드 화면 적용 ("+Width+"x"+Height+")");
        }

        // 게임에 내장된 DxWnd는 창을 4:3으로 고정합니다(KEEPASPECTRATIO). 같은 대상에 ADAPTIVERATIO(flagp 0x800)를 켜면
        // 창 비율이 게임 화면 크기를 따라갑니다. 800×600일 때는 그대로 4:3이라 켜 두어도 원래 화면과 같습니다.
        // 800×600을 16:9로 늘릴 때(on=false)는 끕니다. 그러면 창 비율이 dxwnd.ini의 sizx:sizy를 따릅니다.
        const int AdaptiveRatio=0x800;
        public static void PrepareDxWnd(string gameFolder,bool on) {
            string ini=Path.Combine(gameFolder,"dxwnd","dxwnd.ini");
            try {
                if(!File.Exists(ini))return;
                var enc=Encoding.Default;
                string text=File.ReadAllText(ini,enc);
                bool changed=false;
                foreach(Match m in Regex.Matches(text,@"(?im)^path(\d+)=(.*)$")) {
                    string path=m.Groups[2].Value.Trim();
                    if(!path.EndsWith("\\"+AppInfo.GameExe,StringComparison.OrdinalIgnoreCase)&&!String.Equals(path,AppInfo.GameExe,StringComparison.OrdinalIgnoreCase))continue;
                    string id=m.Groups[1].Value;
                    var f=Regex.Match(text,@"(?im)^flagp"+id+@"=(-?\d+)");
                    if(!f.Success)continue;
                    long v=long.Parse(f.Groups[1].Value);
                    long nv=on?v|AdaptiveRatio:v&~(long)AdaptiveRatio;
                    if(nv==v)continue;
                    text=text.Substring(0,f.Groups[1].Index)+nv+text.Substring(f.Groups[1].Index+f.Groups[1].Length);
                    changed=true;
                }
                if(!changed)return;
                string backup=ini+".esl-backup";
                if(!File.Exists(backup))File.Copy(ini,backup);
                File.WriteAllText(ini,text,enc);
                Log.Write("DxWnd 창 비율을 "+(on?"게임 화면":"16:9")+"에 맞추도록 설정했습니다 (원본: dxwnd.ini.esl-backup).");
            } catch(Exception ex) { Log.Write("DxWnd 설정 실패: "+ex.Message); }
        }

        static byte[] Read(IntPtr h,int addr,int n) {
            var b=new byte[n]; UIntPtr r;
            if(!ReadProcessMemory(h,(IntPtr)addr,b,(UIntPtr)n,out r))throw new Win32Exception();
            return b;
        }
        static void Write(IntPtr h,int addr,byte[] data) {
            uint old; UIntPtr n;
            if(!VirtualProtectEx(h,(IntPtr)addr,(UIntPtr)data.Length,0x40,out old))throw new Win32Exception();
            bool ok=WriteProcessMemory(h,(IntPtr)addr,data,(UIntPtr)data.Length,out n);
            VirtualProtectEx(h,(IntPtr)addr,(UIntPtr)data.Length,old,out old);
            if(!ok)throw new Win32Exception();
        }
        [DllImport("kernel32.dll",SetLastError=true)] static extern bool ReadProcessMemory(IntPtr h,IntPtr addr,byte[] buf,UIntPtr size,out UIntPtr read);
        [DllImport("kernel32.dll",SetLastError=true)] static extern bool WriteProcessMemory(IntPtr h,IntPtr addr,byte[] buf,UIntPtr size,out UIntPtr written);
        [DllImport("kernel32.dll",SetLastError=true)] static extern bool VirtualProtectEx(IntPtr h,IntPtr addr,UIntPtr size,uint prot,out uint old);
    }
}
