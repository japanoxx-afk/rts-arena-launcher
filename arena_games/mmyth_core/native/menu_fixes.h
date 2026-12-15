// Screen fixes outside the battle simulation (local drawing and menu input only).
//
// 1. Victory / defeat banner. States 0x18/0x1A load yfnt\winlogo.spr or loselogo.spr (and the
//    T*logo shade) in 00448580; 00448750 then draws every frame with
//    4B2430(0,0,w,h,frame) at 004487EC and 4B0F50(0,0,w,h,frame) at 0044881F. The position is the
//    640x480 screen's corner, so on a larger battle screen the banner sat at the top left. Both
//    calls are replaced with wrappers that pass ((W-w)/2,(H-h)/2) from the display size
//    115E2FC/115E300 (0 when the sprite is not smaller than the screen: the native position).
//
// 2. Campaign stage map (state 0x0F, 0041B3D0). The four chapters are one wide picture scrolled by
//    4E6608 (0, -640, -1280, -1920 at entry, 0041B33F..). The arrows and the screen-edge strips
//    change a speed 4E9AF8 by one per frame while held and it decays by one per frame afterwards;
//    0041B6E9 calls 41BA80(speed), which moves and clamps the picture. Distance therefore grows
//    with the square of the number of frames an arrow is held, so on a current PC a normal press
//    ran past the second chapter. The call is replaced: one press moves exactly one chapter
//    (640 pixels, about 0.3 s by the clock); holding continues after a pause. The wrapper returns
//    1 so the game keeps its own speed at zero, and 41BA80 still does the move and the clamp.
namespace menufix{
int screenW(){return mem<int32_t>(0x115e2fc);}int screenH(){return mem<int32_t>(0x115e300);}
int centred(int screen,int size){return screen>size&&size>0?(screen-size)/2:0;}
void __fastcall bannerShade(void* self,void*,int,int,int w,int h,void* frame){
 ((void(__thiscall*)(void*,int,int,int,int,void*))0x4b2430)(self,centred(screenW(),(int16_t)w),centred(screenH(),(int16_t)h),w,h,frame);}
void __fastcall bannerLogo(void* self,void*,int,int,int w,int h,void* frame){
 ((void(__thiscall*)(void*,int,int,int,int,void*))0x4b0f50)(self,centred(screenW(),w),centred(screenH(),h),w,h,frame);}
bool installBanner(){
 if(memcmp((void*)0x4487e3,"\x6a\x00\x6a\x00\xb9\xf8\xe2\x15\x01\xe8\x3f\x9c\x06\x00",14)||memcmp((void*)0x448816,"\x6a\x00\x6a\x00\xb9\xf8\xe2\x15\x01\xe8\x2c\x87\x06\x00",14))return false;
 uint8_t a[5]={0xe8},b[5]={0xe8};mem<int32_t>((uintptr_t)a+1)=(int32_t)((uintptr_t)bannerShade-0x4487f1);mem<int32_t>((uintptr_t)b+1)=(int32_t)((uintptr_t)bannerLogo-0x448824);
 return patch(0x4487ec,a,5)&&patch(0x44881f,b,5);
}
const int kPage=640;const DWORD kPageMs=300,kRepeatMs=600;
int scrollTarget=1;DWORD scrollTick=0,scrollArrived=0;bool scrollMoving=false,scrollHeld=false;
// Next chapter boundary from pos (<= 0) in direction dir (+1 = towards 0, the previous chapter).
int nextPage(int pos,int dir){int p=-pos;return dir>0?-((p-1)/kPage*kPage):-((p/kPage+1)*kPage);}
int __cdecl stageScroll(int speed){
 auto move=(int(__cdecl*)(int))0x41ba80;int dir=(int16_t)speed>0?1:(int16_t)speed<0?-1:0;DWORD now=GetTickCount();
 int pos=mem<int16_t>(0x4e6608);
 if(scrollMoving&&now-scrollTick>1000)scrollMoving=false; // left the screen in the middle of a move
 if(!scrollMoving&&dir&&pos+dir<=0&&(!scrollHeld||now-scrollArrived>=kRepeatMs)){scrollTarget=nextPage(pos,dir);scrollMoving=true;scrollTick=now;}
 scrollHeld=dir!=0;
 if(scrollMoving){
  int left=scrollTarget-pos,step=(int)((now-scrollTick)*kPage/kPageMs);scrollTick+=step*kPageMs/kPage;
  if(step>(left<0?-left:left))step=left<0?-left:left;
  if(step){move(left<0?-step:step);int after=mem<int16_t>(0x4e6608);if(after==pos||after==scrollTarget){scrollMoving=false;scrollArrived=now;}}
  else if(!left){scrollMoving=false;scrollArrived=now;}
 }else move(0);
 return 1;
}
bool installStageScroll(){
 if(memcmp((void*)0x41b6e1,"\x66\x8b\x15\xf8\x9a\x4e\x00\x52\xe8\x92\x03\x00\x00\x83\xc4\x04\x85\xc0\x74\x09\x66\xc7\x05\xf8\x9a\x4e\x00\x00\x00",29))return false;
 uint8_t c[5]={0xe8};mem<int32_t>((uintptr_t)c+1)=(int32_t)((uintptr_t)stageScroll-0x41b6ee);return patch(0x41b6e9,c,5);
}
}
void installMenuFixes(){menufix::installBanner();menufix::installStageScroll();}
