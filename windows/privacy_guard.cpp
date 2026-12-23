// Local, visibly labelled privacy surface. No injection, input hooks or persistent display changes.
#define UNICODE
#define _UNICODE
#include <windows.h>
#include <dwmapi.h>
#include <vector>
#include <string>

static std::vector<HWND> screens;
static bool failed=false;
static int countdown=900;

LRESULT CALLBACK privacyProc(HWND hwnd,UINT msg,WPARAM wp,LPARAM lp){
    if(msg==WM_CLOSE || msg==WM_DISPLAYCHANGE || msg==WM_ENDSESSION){PostQuitMessage(1);return 0;}
    if(msg==WM_NCHITTEST)return HTTRANSPARENT;
    if(msg==WM_PAINT){
        PAINTSTRUCT ps;
        HDC dc=BeginPaint(hwnd,&ps);
        RECT area;
        GetClientRect(hwnd,&area);
        HBRUSH brush=CreateSolidBrush(RGB(14,24,49));
        FillRect(dc,&area,brush);
        DeleteObject(brush);
        SetBkMode(dc,TRANSPARENT);
        SetTextColor(dc,RGB(196,227,255));
        int s=GetDpiForWindow(hwnd);
        HFONT font=CreateFontW(-MulDiv(21,s,96),0,0,0,FW_MEDIUM,0,0,0,DEFAULT_CHARSET,
            OUT_DEFAULT_PRECIS,CLIP_DEFAULT_PRECIS,CLEARTYPE_QUALITY,0,L"Microsoft YaHei UI");
        auto old=SelectObject(dc,font);
        std::wstring label=L"NearScreen   ·   远程协助进行中   /   隐私屏幕\n\nCtrl + Alt + F10   恢复本地显示\nCtrl + Alt + F11   结束共享并恢复显示\n\n"
            +std::to_wstring(countdown)+L" 秒后自动恢复本地显示";
        RECT box=area;
        DrawTextW(dc,label.c_str(),-1,&box,DT_CENTER|DT_CALCRECT|DT_NOPREFIX);
        area.top=std::max(0L,(area.bottom-box.bottom)/2);
        DrawTextW(dc,label.c_str(),-1,&area,DT_CENTER|DT_NOPREFIX);
        SelectObject(dc,old);
        DeleteObject(font);
        EndPaint(hwnd,&ps);
        return 0;
    }
    return DefWindowProcW(hwnd,msg,wp,lp);
}

BOOL CALLBACK cover(HMONITOR,HDC,LPRECT r,LPARAM){
    HWND w=CreateWindowExW(WS_EX_NOACTIVATE|WS_EX_TOPMOST|WS_EX_TRANSPARENT|WS_EX_LAYERED|WS_EX_TOOLWINDOW,
        L"NearScreenPrivacy",L"NearScreen 隐私屏幕",WS_POPUP,r->left,r->top,r->right-r->left,r->bottom-r->top,
        nullptr,nullptr,GetModuleHandle(nullptr),nullptr);
    DWORD flags=0;
    if(!w || !SetLayeredWindowAttributes(w,0,255,LWA_ALPHA) || !SetWindowDisplayAffinity(w,0x11)
        || !GetWindowDisplayAffinity(w,&flags) || flags!=0x11){
        if(w)DestroyWindow(w);
        failed=true;
        return FALSE;
    }
    screens.push_back(w);
    return TRUE;
}

int main(){
    SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    HANDLE input=GetStdHandle(STD_INPUT_HANDLE);
    if(GetFileType(input)!=FILE_TYPE_PIPE)return 10;
    BOOL dwm=FALSE;
    if(FAILED(DwmIsCompositionEnabled(&dwm))||!dwm)return 11;
    if(!RegisterHotKey(nullptr,1,MOD_ALT|MOD_CONTROL|MOD_NOREPEAT,VK_F10) ||
       !RegisterHotKey(nullptr,2,MOD_ALT|MOD_CONTROL|MOD_NOREPEAT,VK_F11))return 12;
    WNDCLASSW wc{};
    wc.lpfnWndProc=privacyProc;
    wc.lpszClassName=L"NearScreenPrivacy";
    wc.hInstance=GetModuleHandle(nullptr);
    if(!RegisterClassW(&wc)||!EnumDisplayMonitors(nullptr,nullptr,cover,0)||failed||screens.empty())return 13;
    for(auto w:screens){ShowWindow(w,SW_SHOWNOACTIVATE);UpdateWindow(w);}
    DwmFlush();
    DWORD n;
    if(!WriteFile(GetStdHandle(STD_OUTPUT_HANDLE),"OK",2,&n,nullptr))return 14;
    ULONGLONG start=GetTickCount64(),beat=start;
    for(;;){
        MSG msg;
        while(PeekMessage(&msg,nullptr,0,0,PM_REMOVE)){
            if(msg.message==WM_QUIT)return 1;
            if(msg.message==WM_HOTKEY)return msg.wParam==2?2:1;
            DispatchMessage(&msg);
        }
        auto now=GetTickCount64();
        if(now-beat>4000 || now-start>900000)return 3;
        DWORD ready=0;
        if(!PeekNamedPipe(input,nullptr,0,nullptr,&ready,nullptr))return 4;
        if(ready){
            char command;
            if(!ReadFile(input,&command,1,&n,nullptr)||n!=1||command!='.')return 0;
            beat=now;
        }
        int left=900-int((now-start)/1000);
        if(left!=countdown){
            // Yield to secure desktops and system consent dialogs.
            HDESK current=OpenInputDesktop(0,FALSE,DESKTOP_READOBJECTS);
            if(!current)return 5;
            CloseDesktop(current);
            wchar_t klass[96]{};
            GetClassNameW(GetForegroundWindow(),klass,96);
            if(!lstrcmpW(klass,L"#32770")||!lstrcmpW(klass,L"Credential Dialog Xaml Host"))return 5;
            countdown=left;
            for(auto w:screens)InvalidateRect(w,nullptr,FALSE);
        }
        MsgWaitForMultipleObjects(0,nullptr,FALSE,60,QS_ALLINPUT);
    }
}
