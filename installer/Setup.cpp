// Windows per-user beta installer. Build with build-setup.ps1.
#define NOMINMAX
#include <windows.h>
#include <shlobj.h>
#include <dwmapi.h>
#include <gdiplus.h>
#include <bcrypt.h>
#include <winhttp.h>
#include <filesystem>
#include <fstream>
#include <thread>
#include <memory>
#include <algorithm>
#include <vector>
#include "package.h"

namespace fs = std::filesystem;
using std::wstring;
using namespace Gdiplus;
namespace {
constexpr COLORREF bg=RGB(10,10,10), panel=RGB(17,17,17), line=RGB(52,56,56),
    fg=RGB(230,230,230), muted=RGB(172,179,179), green=RGB(111,191,138);
constexpr UINT Update=WM_APP+1, Finished=WM_APP+2;
enum { Destination=100, Browse, Desktop, Menu, Source, Details, Secondary, Primary, Log };
HWND window;
HFONT body,bold,small,heading,brand;
HBRUSH background;
HICON logo;
int stage=0, progress=0;
bool expanded=false, sidebarLog=false, localPackage=false;
wstring destination,status;
fs::path location;
#include "Prerequisites.h"
HWND item(int id){ return GetDlgItem(window,id); }
Color color(COLORREF c){ return Color(GetRValue(c),GetGValue(c),GetBValue(c)); }

void text(HDC dc, const wstring &str,int x,int y,int w,int h,HFONT font,COLORREF ink,UINT flags=DT_LEFT){
    RECT r{x,y,x+w,y+h};
    auto old=SelectObject(dc,font);
    SetBkMode(dc,TRANSPARENT);
    SetTextColor(dc,ink);
    DrawTextW(dc,str.c_str(),-1,&r,DT_SINGLELINE|DT_VCENTER|DT_NOPREFIX|flags);
    SelectObject(dc,old);
}
void box(HDC dc,int x,int y,int w,int h,COLORREF fill,COLORREF edge,int radius=6){
    Graphics g(dc);
    g.SetSmoothingMode(SmoothingModeAntiAlias);
    GraphicsPath p;
    int d=radius*2;
    p.AddArc(x,y,d,d,180,90);
    p.AddArc(x+w-d,y,d,d,270,90);
    p.AddArc(x+w-d,y+h-d,d,d,0,90);
    p.AddArc(x,y+h-d,d,d,90,90);
    p.CloseFigure();
    SolidBrush brush(color(fill));
    Pen border(color(edge));
    g.FillPath(&brush,&p);
    g.DrawPath(&border,&p);
}
void tick(Graphics &g,int x,int y,int r, COLORREF ink){
    Pen pen(color(ink),2);
    g.DrawLine(&pen,x-r/2,y,x-r/8,y+r/3);
    g.DrawLine(&pen,x-r/8,y+r/3,x+r/2,y-r/3);
}
void step(HDC dc,int x,int y,int i,int radius=14){
    Graphics g(dc);
    g.SetSmoothingMode(SmoothingModeAntiAlias);
    bool done=i<stage || stage==2, active=i==stage;
    COLORREF fill=done?RGB(28,53,37):active?RGB(255,255,255):bg;
    SolidBrush brush(color(fill));
    Pen border(color(done||active?fill:line));
    g.FillEllipse(&brush,x-radius,y-radius,2*radius,2*radius);
    g.DrawEllipse(&border,x-radius,y-radius,2*radius,2*radius);
    if(done){ tick(g,x,y,radius,green); return; }
    // Center the visible outline, excluding the font's side bearings and leading.
    WCHAR digit=wchar_t(L'1'+i);
    FontFamily family(L"Segoe UI");
    GraphicsPath outline;
    outline.AddString(&digit,1,&family,FontStyleRegular,13.f,PointF(0,0),StringFormat::GenericTypographic());
    RectF bounds;
    outline.GetBounds(&bounds);
    g.TranslateTransform(x-bounds.X-bounds.Width/2, y-bounds.Y-bounds.Height/2);
    SolidBrush ink(color(active?bg:fg));
    g.FillPath(&ink,&outline);
}
void paint(HDC dc){
    RECT client;
    GetClientRect(window,&client);
    FillRect(dc,&client,background);
    DrawIconEx(dc,30,18,logo,40,40,0,nullptr,DI_NORMAL);
    text(dc,L"HelixSeed Setup",83,24,250,28,brand,fg);
    text(dc,L"Windows x64",640,25,165,26,small,muted,DT_RIGHT);
    box(dc,822,23,106,30,panel,line,14);
    text(dc,VERSION,822,23,106,30,small,fg,DT_CENTER);
    auto divider=[&](int x,int y,int w,int h){
        RECT r{x,y,x+w,y+h};
        SetDCBrushColor(dc,line);
        FillRect(dc,&r,(HBRUSH)GetStockObject(DC_BRUSH));
    };
    divider(0,76,client.right,1);
    divider(0,530,client.right,1);
    for(int row=0; row<2; ++row)
        divider(50,162+64*row,1,26);
    divider(32,316,204,1);
    const wchar_t* labels[]={L"Options",L"Installation",L"Finish"};
    for(int i=0;i<3;i++){
        int y=143+i*64;
        step(dc,50,y,i);
        text(dc,labels[i],82,y-13,162,26,i==stage?bold:body,i==stage?fg:muted);
    }
    if(!sidebarLog){
        text(dc,L"System checks",32,334,202,26,bold,fg);
        for(int i=0;i<4;i++){
            int y=382+34*i;
            bool ready=i==3?runtime.cuda:runtime.ready[i];
            COLORREF accent=ready?green:RGB(233,187,115);
            {
                Graphics g(dc);
                g.SetSmoothingMode(SmoothingModeAntiAlias);
                SolidBrush fill(color(ready?RGB(25,49,34):RGB(60,43,22)));
                g.FillEllipse(&fill,32,y-9,18,18);
                if(ready)tick(g,41,y,9,accent);
                else{
                    Pen pen(color(accent),1.5f);
                    g.DrawLine(&pen,37,y,45,y);
                    if(i!=3)g.DrawLine(&pen,41,y-4,41,y+4);
                }
            }
            text(dc,i==3?L"CUDA driver":required[i].label,60,y-12,122,24,small,fg);
            text(dc,ready?L"Ready":i==3?L"Check":L"Install",179,y-12,57,24,small,accent,DT_RIGHT);
        }
    }
    box(dc,268,104,660,398,panel,line,10);
    if(!stage){
        text(dc,L"Install HelixSeed",303,126,580,40,heading,fg);
        text(dc,L"Minecraft Java Edition  26.1 \u2013 26.4.1",304,167,580,26,body,muted);
        text(dc,localPackage?L"Local package":L"App download  " DOWNLOAD_SIZE,669,167,223,26,small,muted,DT_RIGHT);
        text(dc,L"Destination folder",304,211,580,26,bold,fg);
        box(dc,304,245,466,42,bg,GetFocus()==item(Destination)?green:line);
        divider(304,310,588,1);
        text(dc,L"Installation options",304,326,580,26,bold,fg);
    }else{
        bool done=stage==2;
        if(done) step(dc,328,172,2,24);
        text(dc,done?L"HelixSeed is ready":L"Installing HelixSeed",done?370:304,151,520,42,heading,fg);
        text(dc,done?L"Installation complete":status,304,240,502,26,bold,done?green:fg);
        box(dc,304,286,588,12,line,line);
        if(progress)box(dc,304,286,std::max(12,588*progress/100),12,green,green);
        text(dc,std::to_wstring(progress)+L"%",806,240,86,26,bold,fg,DT_RIGHT);
        divider(304,335,588,1);
        text(dc,L"Destination folder",304,366,588,26,bold,fg);
        text(dc,destination,304,400,588,26,body,muted,DT_PATH_ELLIPSIS);
        if(done && !runtime.game)
            text(dc,L"Launch your Minecraft version in Prism for game-backed checks.",304,447,590,26,small,muted);
    }
    const wchar_t* note=runtime.missing()?L"Setup will install the marked components. Allow Windows prompts.":
        !runtime.cuda?L"CUDA searches require an NVIDIA GPU and a compatible driver.":
        stage==2?L"Installed for your Windows account":L"All required components are available.";
    text(dc,note,162,552,464,42,small,muted);
}
void drawButton(DRAWITEMSTRUCT &b){
    int id=b.CtlID,w=b.rcItem.right,h=b.rcItem.bottom;
    auto dc=b.hDC;
    wchar_t caption[128];
    GetWindowTextW(b.hwndItem,caption,128);
    bool option=id>=Desktop && id<=Source;
    SetDCBrushColor(dc,option||id==Browse?panel:bg);
    FillRect(dc,&b.rcItem,(HBRUSH)GetStockObject(DC_BRUSH));
    POINT cursor;
    GetCursorPos(&cursor);
    ScreenToClient(b.hwndItem,&cursor);
    bool hover=PtInRect(&b.rcItem,cursor);
    if(option){
        bool checked=GetWindowLongPtrW(b.hwndItem,GWLP_USERDATA);
        box(dc,1,7,17,17,checked?green:bg,checked?green:hover?muted:line,4);
        if(checked){
            Graphics g(dc);
            g.SetSmoothingMode(SmoothingModeAntiAlias);
            tick(g,10,16,9,panel);
        }
        text(dc,caption,33,0,w-34,h,body,hover?RGB(255,255,255):fg);
    }else{
        bool down=b.itemState & ODS_SELECTED;
        COLORREF fill=id==Primary?(down?RGB(190,195,195):hover?RGB(222,230,225):RGB(255,255,255)):(down?line:hover?RGB(35,38,38):RGB(22,22,22));
        box(dc,0,0,w-1,h-1,fill,id==Primary?fill:line);
        text(dc,caption,0,0,w,h,id==Primary?bold:body,id==Primary?bg:fg,DT_CENTER);
    }
    if((b.itemState & ODS_FOCUS) && !(b.itemState & ODS_NOFOCUSRECT)){
        RECT r=b.rcItem; InflateRect(&r,-3,-3); DrawFocusRect(dc,&r);
    }
}
void appendLog(const wstring &message){
    auto h=item(Log);
    SendMessageW(h,EM_SETSEL,-1,-1);
    SendMessageW(h,EM_REPLACESEL,0,(LPARAM)(message+L"\r\n").c_str());
}
void report(int percentage,const wchar_t *message=nullptr){
    SendMessageW(window,Update,percentage,(LPARAM)message);
}
void require(bool ok,const wchar_t *message){ if(!ok) throw wstring(message); }

struct Internet {
    HINTERNET handle;
    ~Internet(){ if(handle)WinHttpCloseHandle(handle); }
};
void download(const wstring &name,const fs::path &target,int start,int end,const Requirement *dep){
    report(start,(L"Downloading "+name).c_str());
    Internet session{WinHttpOpen(L"HelixSeed Setup/" VERSION,WINHTTP_ACCESS_TYPE_AUTOMATIC_PROXY,nullptr,nullptr,0)};
    Internet server{WinHttpConnect(session.handle,dep?dep->host:L"github.com",INTERNET_DEFAULT_HTTPS_PORT,0)};
    wstring url=L"/HelixSeed-MC/HelixSeed/releases/download/v" VERSION L"/"+name;
    if(dep)url=dep->url;
    Internet request{WinHttpOpenRequest(server.handle,L"GET",url.c_str(),nullptr,nullptr,nullptr,WINHTTP_FLAG_SECURE)};
    DWORD code=0,len=sizeof(code);
    require(request.handle && WinHttpSendRequest(request.handle,nullptr,0,nullptr,0,0,0)
        && WinHttpReceiveResponse(request.handle,nullptr)
        && WinHttpQueryHeaders(request.handle,WINHTTP_QUERY_STATUS_CODE|WINHTTP_QUERY_FLAG_NUMBER,nullptr,&code,&len,nullptr)
        && code==200,dep?L"Could not download a prerequisite. Check your connection and retry.":
            L"Could not download the release package. Check your connection and retry.");
    DWORD total=0;
    len=sizeof(total);
    WinHttpQueryHeaders(request.handle,WINHTTP_QUERY_CONTENT_LENGTH|WINHTTP_QUERY_FLAG_NUMBER,nullptr,&total,&len,nullptr);
    std::ofstream file(target,std::ios::binary);
    char data[65536];
    long long received=0;
    int previous=start;
    for(;;){
        DWORD n=0;
        require(WinHttpReadData(request.handle,data,sizeof(data),&n),L"Download interrupted.");
        if(!n)break;
        received+=n;
        require(received<=(dep?512LL*1024*1024:MAX_PACKAGE_SIZE) && !!file.write(data,n),L"Cannot save the download.");
        int percent=total?start+int((end-start)*received/total):start;
        if(percent>previous && percent<=end)report(previous=percent);
    }
    file.close();
    require(!!file,L"Could not finish saving the download.");
}
bool matchesPackage(const fs::path &path,const wchar_t *expected){
    std::ifstream file(path,std::ios::binary);
    BCRYPT_HASH_HANDLE hash=nullptr;
    require(BCryptCreateHash(BCRYPT_SHA256_ALG_HANDLE,&hash,nullptr,0,nullptr,0,0)==0,L"Cannot initialize SHA-256.");
    unsigned char data[65536],digest[32];
    bool good=true;
    while(file.read((char*)data,sizeof(data)) || file.gcount()){
        if(BCryptHashData(hash,data,(ULONG)file.gcount(),0)!=0){ good=false; break; }
    }
    good=good && file.eof() && BCryptFinishHash(hash,digest,sizeof(digest),0)==0;
    BCryptDestroyHash(hash);
    if(!good)return false;
    const wchar_t *hex=L"0123456789abcdef";
    wstring value;
    for(auto byte:digest){ value+=hex[byte>>4]; value+=hex[byte&15]; }
    return value==expected;
}

fs::path packageCache(){
    auto base=knownFolder(CSIDL_LOCAL_APPDATA);
    return base.is_absolute()?base/L"Programs/HelixSeed/Packages":fs::path{};
}

// Always hash the private staging copy. Never extract directly from a shared download folder.
bool tryLocal(const fs::path &input,const fs::path &path,const wchar_t *expected,int start){
    if(!present(input))return false;
    report(start,L"Checking local package");
    std::error_code ec;
    if(fs::copy_file(input,path,ec)){
        // CopyFile also copies the read-only attribute. Only change the private copy.
        SetFileAttributesW(path.c_str(),FILE_ATTRIBUTE_NORMAL);
        if(matchesPackage(path,expected))return true;
    }
    fs::remove(path,ec);
    require(!ec,L"Cannot clear the temporary package. Check folder permissions.");
    report(start,L"Local package is unreadable or outdated. Trying another copy.");
    return false;
}

void package(const fs::path &folder,const wchar_t *name,const wchar_t *expected,int start,int end,const Requirement *dep=nullptr){
    auto path=folder/name;
    if(tryLocal(location/name,path,expected,start))return;
    if(dep && present(location/name))throw wstring(L"Local prerequisite failed verification. Replace the file and retry.");
    if(!dep && wstring(name)==APP_FILE){
        auto cache=packageCache();
        if(!cache.empty() && cache!=location && tryLocal(cache/name,path,expected,start))return;
    }
    download(name,path,start,end-2,dep);
    report(end-1,L"Verifying download");
    require(matchesPackage(path,expected),L"Downloaded package failed SHA-256 verification. Check your version of Setup and retry.");
}

bool savePackage(const fs::path &staged,const fs::path &cache){
    if(cache.empty())return false;
    std::error_code ec;
    fs::create_directories(cache,ec);
    if(ec)return false;
    auto target=cache/APP_FILE;
    // Keep an existing offline package beside Setup untouched, even when it is stale.
    if(fs::equivalent(location,cache,ec) && present(target))return matchesPackage(target,APP_HASH);
    auto pending=cache/(staged.parent_path().filename().wstring()+L".tmp");
    if(!fs::copy_file(staged,pending,ec)){
        if(ec!=std::errc::file_exists)fs::remove(pending,ec);
        return false;
    }
    if(matchesPackage(pending,APP_HASH) && MoveFileExW(pending.c_str(),target.c_str(),MOVEFILE_REPLACE_EXISTING))return true;
    fs::remove(pending,ec);
    return false;
}
DWORD runPackage(const fs::path &program,const wstring &args,bool elevate){
    SHELLEXECUTEINFOW info{sizeof(info)};
    info.fMask=SEE_MASK_NOCLOSEPROCESS|SEE_MASK_NOASYNC|SEE_MASK_FLAG_NO_UI;
    info.lpVerb=elevate?L"runas":L"open";
    info.lpFile=program.c_str();
    info.lpParameters=args.c_str();
    info.nShow=SW_HIDE;
    if(!ShellExecuteExW(&info) || !info.hProcess)
        throw wstring(L"Windows could not start the prerequisite installer. Check permissions and retry.");
    WaitForSingleObject(info.hProcess,INFINITE);
    DWORD code=1;
    GetExitCodeProcess(info.hProcess,&code);
    CloseHandle(info.hProcess);
    return code;
}
void ensureRuntime(const fs::path &temp){
    auto state=detect();
    SendMessageW(window,RefreshRuntime,0,(LPARAM)&state);
    auto winget=knownFolder(CSIDL_LOCAL_APPDATA)/L"Microsoft/WindowsApps/winget.exe";
    std::error_code ec;
    const bool useWinget=fs::exists(winget,ec);
    for(int i=0;i<3;i++){
        if(state.ready[i]) continue;
        auto &dep=required[i];
        int percent=62+i*10;
        wstring action=wstring(L"Installing ")+dep.label;
        report(percent,action.c_str());
        DWORD code;
        if(useWinget && !present(location/dep.file)){
            wstring args=wstring(L"install --exact --id ")+dep.package+
                L" --source winget --architecture x64 --silent --disable-interactivity"
                L" --accept-package-agreements --accept-source-agreements";
            code=runPackage(winget,args,false);
        }else{
            package(temp,dep.file,dep.sha,percent,percent+6,&dep);
            auto installer=temp/dep.file;
            report(percent+6,action.c_str());
            if(i==1){
                wstring args=L"/i \""+installer.wstring()+L"\" "+dep.arguments;
                code=runPackage(systemFile(L"msiexec.exe"),args,true);
            }else code=runPackage(installer,dep.arguments,i==0);
        }
        state=detect();
        SendMessageW(window,RefreshRuntime,0,(LPARAM)&state);
        if(code==3010 || code==1641)throw wstring(L"Restart Windows to finish installing prerequisites, then run Setup again.");
        if(!state.ready[i])throw action+L" failed (Windows code "+std::to_wstring(code)+L"). Check your connection and approve the Windows prompt, then retry.";
    }
}
void unpack(const fs::path &temp){
    wchar_t system[MAX_PATH];
    GetSystemDirectoryW(system,MAX_PATH);
    auto tar=fs::path(system)/L"tar.exe";
    wstring command=L"tar.exe -xf \"" APP_FILE L"\"";
    STARTUPINFOW si{sizeof(si)};
    PROCESS_INFORMATION process{};
    require(CreateProcessW(tar.c_str(),command.data(),nullptr,nullptr,FALSE,CREATE_NO_WINDOW,
                           nullptr,temp.c_str(),&si,&process),L"Windows tar.exe is required to extract this package.");
    CloseHandle(process.hThread);
    WaitForSingleObject(process.hProcess,INFINITE);
    DWORD code=1;
    GetExitCodeProcess(process.hProcess,&code);
    CloseHandle(process.hProcess);
    require(!code && fs::is_regular_file(temp/APP_ROOT/L"HelixSeed.exe"),L"Extraction failed. Check free disk space.");
}
fs::path knownFolder(int id){
    wchar_t path[MAX_PATH]={};
    SHGetFolderPathW(nullptr,id,nullptr,SHGFP_TYPE_CURRENT,path);
    return path;
}
void shortcut(int folder){
    IShellLinkW *link=nullptr;
    auto target=knownFolder(folder);
    bool ok=false;
    if(!target.empty() && SUCCEEDED(CoCreateInstance(CLSID_ShellLink,nullptr,CLSCTX_INPROC_SERVER,IID_PPV_ARGS(&link)))){
        IPersistFile *file=nullptr;
        if(SUCCEEDED(link->SetPath((destination+L"\\HelixSeed.exe").c_str())) &&
           SUCCEEDED(link->SetWorkingDirectory(destination.c_str())) &&
           SUCCEEDED(link->QueryInterface(IID_PPV_ARGS(&file)))){
            ok=SUCCEEDED(file->Save((target/L"HelixSeed.lnk").c_str(),TRUE));
            file->Release();
        }
        link->Release();
    }
    appendLog(ok?L"Created shortcut in "+target.wstring():L"Could not create shortcut in "+target.wstring());
}
void install(bool source){
    fs::path temp;
    wstring error;
    try {
        require(present(systemFile(L"tar.exe")),L"Windows archive support is missing. Update Windows and retry.");
        fs::path dest=fs::path(destination).lexically_normal();
        if(dest.filename().empty())dest=dest.parent_path();
        require(dest.is_absolute() && dest!=dest.root_path() && dest.filename()!=L"." && dest.filename()!=L"..",
                L"Choose a full installation path.");
        require(!fs::exists(dest) || (fs::is_directory(dest) && fs::is_empty(dest)),L"Choose a new or empty destination folder.");
        GUID guid{};
        wchar_t id[40];
        require(SUCCEEDED(CoCreateGuid(&guid)) && StringFromGUID2(guid,id,40),L"Cannot prepare temporary folder.");
        auto candidate=dest.parent_path()/(wstring(L".helix-")+id);
        require(fs::create_directories(candidate),L"Cannot create installation folder.");
        temp=candidate;
        package(temp,APP_FILE,APP_HASH,2,48);
        if(source)package(temp,SOURCE_FILE,SOURCE_HASH,48,53);
        report(54,L"Extracting application files");
        unpack(temp);
        ensureRuntime(temp);
        auto app=temp/APP_ROOT;
        if(source)fs::rename(temp/SOURCE_FILE,app/SOURCE_FILE);
        report(96,L"Finishing installation");
        if(fs::exists(dest))require(RemoveDirectoryW(dest.c_str()),L"Destination must be empty.");
        fs::rename(app,dest);
        // A cache failure must not turn a successful installation into a failed one.
        bool saved=false;
        try { saved=savePackage(temp/APP_FILE,packageCache()); } catch(...) {}
        report(99,saved?L"Saved verified Windows ZIP in Programs":L"Installed the app but could not save the Windows ZIP in Programs.");
    } catch(const wstring &message){error=message;}
      catch(const std::exception &){error=L"Cannot write installation files. Check folder permissions and free space.";}
    if(!temp.empty()){
        std::error_code ec;
        fs::remove_all(temp,ec);
    }
    PostMessageW(window,Finished,0,(LPARAM)new wstring(error));
}
void showStage(int value){
    stage=value;
    for(int id=Destination;id<=Source;id++) ShowWindow(item(id),stage==0?SW_SHOW:SW_HIDE);
    SetWindowTextW(item(Primary),stage==2?L"Launch":L"Install");
    SetWindowTextW(item(Secondary),stage==2?L"Open folder":L"Cancel");
    ShowWindow(item(Primary),stage==1?SW_HIDE:SW_SHOW);
    ShowWindow(item(Secondary),stage==1?SW_HIDE:SW_SHOW);
    InvalidateRect(window,nullptr,TRUE);
}
void browse(){
    IFileDialog *picker=nullptr;
    if(FAILED(CoCreateInstance(CLSID_FileOpenDialog,nullptr,CLSCTX_INPROC_SERVER,IID_PPV_ARGS(&picker))))return;
    picker->SetOptions(FOS_PICKFOLDERS|FOS_FORCEFILESYSTEM|FOS_PATHMUSTEXIST);
    picker->SetTitle(L"Choose a parent folder for HelixSeed");
    IShellItem *selection=nullptr;
    if(SUCCEEDED(picker->Show(window)) && SUCCEEDED(picker->GetResult(&selection))){
        PWSTR path=nullptr;
        if(SUCCEEDED(selection->GetDisplayName(SIGDN_FILESYSPATH,&path))){
            SetWindowTextW(item(Destination),(fs::path(path)/L"HelixSeed").c_str());
            CoTaskMemFree(path);
        }
        selection->Release();
    }
    picker->Release();
}
constexpr DWORD style=WS_CAPTION|WS_SYSMENU|WS_MINIMIZEBOX|WS_CLIPCHILDREN;
void resize(){
    RECT bounds{0,0,960,616},current{};
    AdjustWindowRect(&bounds,style,FALSE);
    GetWindowRect(window,&current);
    bool opening=current.right==current.left;
    MONITORINFO info{sizeof(info)};
    GetMonitorInfoW(MonitorFromWindow(window,MONITOR_DEFAULTTONEAREST),&info);
    RECT screen=info.rcWork;
    int h=bounds.bottom-bounds.top,w=bounds.right-bounds.left;
    int available=screen.bottom-screen.top-h;
    sidebarLog=expanded && available<110;
    if(expanded){
        if(sidebarLog){
            MoveWindow(item(Log),32,336,204,166,TRUE);
        }else{
            int extra=std::min(150,available);
            MoveWindow(item(Log),32,616,896,extra-22,TRUE);
            h+=extra;
        }
    }
    InvalidateRect(window,nullptr,TRUE);
    int x=opening?(screen.right+screen.left-w)/2:current.left;
    int y=opening?(screen.bottom+screen.top-h)/2:current.top;
    SetWindowPos(window,nullptr,x,std::max<LONG>(screen.top,std::min<LONG>(y,screen.bottom-h)),w,h,SWP_NOZORDER);
}
void createUi(){
    auto font=[](int height,int weight){
        return CreateFontW(-height,0,0,0,weight,0,0,0,DEFAULT_CHARSET,0,0,CLEARTYPE_QUALITY,0,L"Segoe UI");
    };
    body=font(15,400); bold=font(15,600); small=font(13,400); heading=font(27,600); brand=font(18,600);
    background=CreateSolidBrush(bg);
    BOOL dark=TRUE;
    DwmSetWindowAttribute(window,20,&dark,sizeof(dark));
    auto add=[](int id,const wchar_t *title,int x,int y,int w,int h,DWORD edit=0){
        HWND control=CreateWindowExW(0,edit?L"EDIT":L"BUTTON",title,
            WS_CHILD|WS_TABSTOP|WS_VISIBLE|(edit?edit:BS_OWNERDRAW),x,y,w,h,
            window,(HMENU)(INT_PTR)id,GetModuleHandleW(nullptr),nullptr);
        SendMessageW(control,WM_SETFONT,(WPARAM)body,FALSE);
    };
    auto path=knownFolder(CSIDL_LOCAL_APPDATA)/L"Programs/HelixSeed/app";
    add(Destination,path.make_preferred().c_str(),318,257,438,22,ES_AUTOHSCROLL);
    add(Browse,L"Browse…",784,245,108,42);
    add(Desktop,L"Create a desktop shortcut",304,354,588,32);
    add(Menu,L"Add HelixSeed to the Start menu",304,394,588,32);
    add(Source,L"Include a copy of the source code",304,434,588,32);
    SetWindowLongPtrW(item(Desktop),GWLP_USERDATA,1);
    SetWindowLongPtrW(item(Menu),GWLP_USERDATA,1);
    add(Details,L"View log",32,553,110,40);
    add(Secondary,L"Cancel",640,553,132,40);
    add(Primary,L"Install",786,553,142,40);
    add(Log,L"",32,616,896,126,ES_MULTILINE|ES_READONLY|WS_VSCROLL|ES_AUTOVSCROLL);
    ShowWindow(item(Log),SW_HIDE);
    appendLog(L"HelixSeed " VERSION L"  |  Windows x64");
    for(int i=0;i<3;++i)
        appendLog(wstring(required[i].label)+(runtime.ready[i]?L" ready":L" will be installed"));
    if(!runtime.cuda)appendLog(L"Install an NVIDIA driver for CUDA features.");
    resize();
}
void command(int id){
    if(id==Details){
        expanded=!expanded;
        resize();
        ShowWindow(item(Log),expanded?SW_SHOW:SW_HIDE);
        SetWindowTextW(item(Details),expanded?L"Hide log":L"View log");
    }else if(stage==1)return;
    else if(id==Secondary && !stage) DestroyWindow(window);
    else if(stage==2 && (id==Primary||id==Secondary)){
        if(id==Primary && !runtime.java.empty()){
            SetEnvironmentVariableW(L"JAVA_HOME",runtime.java.c_str());
            SetEnvironmentVariableW(L"HELIXSEED_JAVA25",(runtime.java/L"bin/java.exe").c_str());
            auto search=(runtime.java/L"bin").wstring()+L";"+variable(L"PATH").wstring();
            SetEnvironmentVariableW(L"PATH",search.c_str());
        }
        auto file=id==Primary?destination+L"\\HelixSeed.exe":destination;
        if((INT_PTR)ShellExecuteW(window,L"open",file.c_str(),nullptr,destination.c_str(),SW_SHOW)>32 && id==Primary)
            DestroyWindow(window);
    }else if(id==Browse)browse();
    else if(id>=Desktop && id<=Source){
        SetWindowLongPtrW(item(id),GWLP_USERDATA,!GetWindowLongPtrW(item(id),GWLP_USERDATA));
        InvalidateRect(item(id),nullptr,TRUE);
    }else if(id==Primary){
        wchar_t path[32768];
        GetWindowTextW(item(Destination),path,32768);
        destination=path;
        appendLog(L"Installing to "+destination);
        progress=0;
        showStage(1);
        bool includeSource=GetWindowLongPtrW(item(Source),GWLP_USERDATA)!=0;
        std::thread([includeSource]{
            auto hr=CoInitializeEx(nullptr,COINIT_APARTMENTTHREADED);
            install(includeSource);
            if(SUCCEEDED(hr))CoUninitialize();
        }).detach();
    }
}
LRESULT CALLBACK procedure(HWND h,UINT msg,WPARAM wp,LPARAM lp){
    switch(msg){
    case WM_TIMER:{
        static HWND previous=nullptr;
        POINT cursor;
        GetCursorPos(&cursor);
        HWND current=WindowFromPoint(cursor);
        if(GetParent(current)!=h || GetDlgCtrlID(current)<Browse || GetDlgCtrlID(current)>Primary)current=nullptr;
        if(current!=previous){
            if(previous)InvalidateRect(previous,nullptr,FALSE);
            if(current)InvalidateRect(current,nullptr,FALSE);
            previous=current;
        }
        return 0;
    }
    case WM_SETCURSOR:
        if(GetDlgCtrlID((HWND)wp)>=Browse && GetDlgCtrlID((HWND)wp)<=Primary){
            SetCursor(LoadCursorW(nullptr,IDC_HAND));
            return TRUE;
        }
        break;
    case WM_ERASEBKGND:return 1;
    case WM_PAINT:{
        PAINTSTRUCT ps;
        auto dc=BeginPaint(h,&ps);
        RECT r; GetClientRect(h,&r);
        auto buffer=CreateCompatibleDC(dc);
        auto bitmap=CreateCompatibleBitmap(dc,r.right,r.bottom);
        auto prev=SelectObject(buffer,bitmap);
        paint(buffer);
        BitBlt(dc,0,0,r.right,r.bottom,buffer,0,0,SRCCOPY);
        SelectObject(buffer,prev);
        DeleteObject(bitmap);
        DeleteDC(buffer);
        EndPaint(h,&ps);
        return 0;
    }
    case WM_PRINTCLIENT:paint((HDC)wp);return 0;
    case WM_DRAWITEM:drawButton(*(DRAWITEMSTRUCT*)lp);return TRUE;
    case WM_CTLCOLORSTATIC:
    case WM_CTLCOLOREDIT:
        SetTextColor((HDC)wp,fg); SetBkColor((HDC)wp,bg);return (LRESULT)background;
    case WM_COMMAND:
        if(HIWORD(wp)==EN_SETFOCUS || HIWORD(wp)==EN_KILLFOCUS)InvalidateRect(h,nullptr,FALSE);
        if(HIWORD(wp)==BN_CLICKED)command(LOWORD(wp));
        return 0;
    case Update:
        progress=int(wp);
        if(lp){status=(const wchar_t*)lp;appendLog(status);}
        InvalidateRect(h,nullptr,FALSE);
        return 0;
    case RefreshRuntime:
        runtime=*reinterpret_cast<Runtime*>(lp);
        InvalidateRect(h,nullptr,FALSE);
        return 0;
    case Finished:{
        std::unique_ptr<wstring> error((wstring*)lp);
        if(!error->empty()){
            appendLog(*error);
            showStage(0);
            MessageBoxW(h,error->c_str(),L"Installation failed",MB_ICONERROR);
        }else{
            if(GetWindowLongPtrW(item(Desktop),GWLP_USERDATA))shortcut(CSIDL_DESKTOPDIRECTORY);
            if(GetWindowLongPtrW(item(Menu),GWLP_USERDATA))shortcut(CSIDL_PROGRAMS);
            progress=100;
            appendLog(L"Installation complete.");
            showStage(2);
        }
        return 0;
    }
    case WM_CLOSE:if(stage==1)return 0;break;
    case WM_DESTROY:KillTimer(h,1);PostQuitMessage(0);return 0;
    }
    return DefWindowProcW(h,msg,wp,lp);
}
}
int WINAPI wWinMain(HINSTANCE instance,HINSTANCE,PWSTR,int show){
    wchar_t exe[32768];
    GetModuleFileNameW(nullptr,exe,32768);
    location=fs::path(exe).parent_path();
    OleInitialize(nullptr);
    GdiplusStartupInput input;
    ULONG_PTR token;
    GdiplusStartup(&token,&input,nullptr);
    logo=(HICON)LoadImageW(instance,MAKEINTRESOURCEW(101),IMAGE_ICON,40,40,0);
    WNDCLASSW wc{};
    wc.lpszClassName=L"HelixSeedBetaSetup";
    wc.lpfnWndProc=procedure;
    wc.hInstance=instance;
    wc.hCursor=LoadCursorW(nullptr,IDC_ARROW);
    wc.hIcon=logo;
    RegisterClassW(&wc);
    window=CreateWindowW(wc.lpszClassName,L"HelixSeed Setup",style,0,0,0,0,nullptr,nullptr,instance,nullptr);
    if(!window)return 1;
    runtime=detect();
    auto cache=packageCache();
    localPackage=present(location/APP_FILE) || (!cache.empty() && present(cache/APP_FILE));
    createUi();
    SetTimer(window,1,65,nullptr);
    ShowWindow(window,show);
    MSG message;
    while(GetMessageW(&message,nullptr,0,0)>0){
        if(message.message==WM_KEYDOWN && message.wParam==VK_RETURN){
            int id=GetDlgCtrlID(message.hwnd);
            command(id==Browse||id==Details||id==Secondary?id:Primary);
        }else if(message.message==WM_KEYDOWN && message.wParam==VK_ESCAPE){
            SendMessageW(window,WM_CLOSE,0,0);
        }else if(!IsDialogMessageW(window,&message)){
            TranslateMessage(&message);
            DispatchMessageW(&message);
        }
    }
    GdiplusShutdown(token);
    OleUninitialize();
    return 0;
}
