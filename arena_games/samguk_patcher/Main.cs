// 삼국통일 게임 패치 도우미 (통합런처가 쓴 연결부 — 패치 코드는 원본 samguk 의 *Patch.cs 를 그대로 컴파일한다).
//
// 원본 런처 SamKookLauncher.cs StartGame 이 하는 패치 순서를 그대로 부른다. 순서가 원본과 같은지는
// tests/test_samguk_engine.py 가 원본 글에서 확인한다 (원본이 바뀌면 그 시험이 실패한다).
//
//   samguk-patch.exe patch  <원본 SamKook.exe> <만들 exe> <서버 IPv4> <sync 기록 경로> <옵션> <결과 파일>
//   samguk-patch.exe report <sync 기록 .bin> <결과 파일>
// 옵션 = 쉼표로 나눈 이름: spin,latency,select36,rally,timer,rice,observer
// 결과 파일(UTF-8): 성공하면 첫 줄 "OK" + 둘째 줄 동기화 프로필, 실패하면 "FAIL" + 까닭. 종료 코드 0 / 1.
// report: 기록이 없으면 종료 코드 3, 있으면 결과 파일에 글.
using System;
using System.Collections.Generic;
using System.IO;
using System.Text;

namespace SamKookFreeNet {
  static class ArenaPatch {
    static int Main(string[] a) {
      string result=a.Length>0?a[a.Length-1]:null;
      try {
        if(a.Length==3 && a[0]=="report") {
          string text=SyncSafetyPatch.ReadReport(a[1]);
          if(text==null)return 3;
          File.WriteAllText(result,text,new UTF8Encoding(false));
          return 0;
        }
        if(a.Length!=7 || a[0]!="patch")throw new ArgumentException("usage");
        var on=new HashSet<string>(a[5].Split(new[]{','},StringSplitOptions.RemoveEmptyEntries));
        bool reduceSpin=on.Contains("spin"),lowLatency=on.Contains("latency"),extendedSelection=on.Contains("select36"),
          rightRally=on.Contains("rally"),gameTimer=on.Contains("timer"),riceRally=on.Contains("rice"),observerMode=on.Contains("observer");
        string source=a[1],patched=a[2],targetText=a[3],syncLog=a[4];
        // ↓ 원본 StartGame 과 같은 순서
        var data=QueuePatch.ApplyAddress(File.ReadAllBytes(source),targetText);
        if(reduceSpin)QueuePatch.ReduceSenderSpin(data);
        if(lowLatency)QueuePatch.ReduceMultiplayerLatency(data);
        if(extendedSelection)data=SelectionPatch.Apply(data);
        data=GameQualityPatch.Apply(data,rightRally,gameTimer);
        if(riceRally)data=GameQualityPatch.ApplyRiceRally(data);
        if(observerMode)data=ObserverPatch.Apply(data);
        data=NetworkLifecyclePatch.Apply(data);
        data=SyncSafetyPatch.Apply(data,syncLog,lowLatency,extendedSelection,riceRally,observerMode);
        File.WriteAllBytes(patched,data);
        File.WriteAllText(result,"OK\n"+SyncSafetyPatch.Profile(lowLatency,extendedSelection,riceRally,observerMode)+"\n",new UTF8Encoding(false));
        return 0;
      } catch(Exception ex) {
        try { if(result!=null)File.WriteAllText(result,"FAIL\n"+ex.Message+"\n",new UTF8Encoding(false)); } catch { }
        return 1;
      }
    }
  }
}
