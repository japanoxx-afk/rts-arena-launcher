// Command button hotkeys (included by replay.cpp; every mode except playback).
//
// The battle command buttons are a table of 16-byte entries at 7A12C0, filled
// once by 420AC0 with 420A50(type, icon, flag, KEY, key, &label, 0):
//   +0 type  +2 icon  +4 flag  +6 key (virtual key, compared by 4234E5)
//   +7 lower-case key  +8 label text pointer  +C 0
// The pressed key reaches 4234E5 through the input queue (78C2E8, key at
// 7CA360) and is compared with +6 of the button in each panel slot.
//
// Changes (2026-12-06, owner's request): 사수 (hold position, label 13700 at
// CA1BC4, entry 22 = 7A1420) O -> H.
//
// Both the table (already filled when the engine arrives) and the pushes that
// fill it (in case the game fills it again) are changed, each only if it still
// holds the original key. Local only: commands go over the network and into
// replays, keys never do.
struct ButtonKey{unsigned entry;uint8_t from,to;};
const ButtonKey buttonKeys[]={{22,'O','H'}};
void installButtonKeys(){
 for(const ButtonKey& b:buttonKeys){
  uintptr_t entry=0x7a12c0+b.entry*16;
  uint8_t keys[2]={b.to,(uint8_t)(b.to|0x20)};
  if(mem<uint8_t>(entry+6)==b.from&&mem<uint8_t>(entry+7)==(uint8_t)(b.from|0x20))patch(entry+6,keys,2);
  // 420AC0: ... 6A lower 6A UPPER 6A x (or 68 x32) ... B9 <entry>  (mov ecx,entry; call 420A50)
  for(uintptr_t at=0x420ac0;at+5<0x421400;++at){
   if(mem<uint8_t>(at)!=0xb9||mem<uint32_t>(at+1)!=(uint32_t)entry)continue;
   for(uintptr_t p=at-4;p>=at-24;--p)
    if(mem<uint8_t>(p)==0x6a&&mem<uint8_t>(p+1)==(uint8_t)(b.from|0x20)&&mem<uint8_t>(p+2)==0x6a&&mem<uint8_t>(p+3)==b.from){
     uint8_t code[4]={0x6a,keys[1],0x6a,keys[0]};patch(p,code,4);break;
    }
   break;
  }
 }
}
