// Production/research cancel from the HUD (included by replay.cpp; every mode).
//
// Right-clicking a unit or research button in the HUD queues the button's own
// command with the right-button bit (423970..423A38: A6EF82 = command,
// A6EF84 |= 4, A6EF80 = 0) and 46ECDE sends it with flag 1. The simulation's
// production branch (461784, [order+0x38C] == 1) then removes one reservation
// of that type from the building's list (+0x41C: 12-byte entries, count at
// +0xF0, at most 20) with 439590 and refunds its cost.
//
// 1. The rally hook a recipe installs at 46CCF0 (scripts/game_features.py) turns
//    every right-click with one own building selected into a rally order. It
//    runs after the HUD buttons in the same frame (46E42C / 46E4DC follow
//    423030 at 46E3EA) and overwrote the cancel. rallyGate keeps the rally only
//    when nothing else is pending (A6EF82 == 0) or the pending command is the
//    cursor's own default (A6EF84 == 8, set by 46CCF0 itself); a command a HUD
//    button set this frame goes to the original code, which leaves it alone.
//    Local input only.
// 2. 439590 removes the FIRST reservation of the type, i.e. the one being
//    produced, even when more of the same type are waiting. cancelLatest
//    removes the LAST one, so waiting reservations go first and the unit in
//    production is cancelled only when it is the only one left (2026-12-06,
//    owner's request). Simulation rule: installed in playback too, and every
//    player needs the same engine (replays and matches that never right-click
//    a queued type are unchanged).
uintptr_t rallyTarget=0,rallyNative=0x46ccf8;
__declspec(naked) void rallyGate(){__asm {
 cmp word ptr ds:[0xa6ef82],0
 je rally
 cmp word ptr ds:[0xa6ef84],8
 je rally
 cmp word ptr ds:[0xa6ef82],0
 jmp [rallyNative]
rally:
 jmp [rallyTarget]
}}
int __fastcall cancelLatest(uint8_t* list,int,int command){
 int16_t n=*(int16_t*)(list+0xf0),type=(int16_t)command;
 for(int i=n-1;i>=0;--i){
  if(*(int16_t*)(list+i*12)!=type)continue;
  memmove(list+i*12,list+(i+1)*12,(size_t)(n-1-i)*12);
  *(int16_t*)(list+0xf0)=(int16_t)(n-1);
  return 1;
 }
 return 0;
}
bool installHudCancel(){
 bool ok=true;
 // 46CCF0: recipe hook = E9 rel32 (8 bytes with padding) to the rally code.
 if(mem<uint8_t>(0x46ccf0)==0xe9){
  rallyTarget=0x46ccf5+mem<int32_t>(0x46ccf1);
  ok=jump(0x46ccf0,(void*)rallyGate,5)&&ok;
 }
 // 4617CA: call 439590 (remove first reservation of the type).
 if(mem<uint8_t>(0x4617ca)==0xe8&&0x4617cf+mem<int32_t>(0x4617cb)==0x439590){
  uint8_t call[5]={0xe8};mem<int32_t>((uintptr_t)call+1)=(int32_t)((uintptr_t)cancelLatest-0x4617cf);
  ok=patch(0x4617ca,call,5)&&ok;
 }
 return ok;
}
