// Runtime checks use installed files, including portable Java and Prism locations.
struct Requirement {
    const wchar_t *label;
    const wchar_t *package;
    const wchar_t *host;
    const wchar_t *url;
    const wchar_t *sha;
    const wchar_t *file;
    const wchar_t *arguments;
};
constexpr Requirement required[]={
    {L"Visual C++ x64",L"Microsoft.VCRedist.2015+.x64",L"download.visualstudio.microsoft.com",
     L"/download/pr/78d061c5-9ef3-42ab-98ed-3309d1095dc4/9C02C9ED120F671B900E6B9471D890E3B2414117A7E53F4AE2E855466FA2B7C9/VC_redist.x64.exe",
     L"9c02c9ed120f671b900e6b9471d890e3b2414117a7e53f4ae2e855466fa2b7c9",
     L"VC_redist.x64.exe",L"/install /quiet /norestart"},
    {L"Java 25 JDK",L"Microsoft.OpenJDK.25",L"aka.ms",
     L"/download-jdk/microsoft-jdk-25.0.5.1-1-windows-x64.msi",
     L"d6930af2043602701cee23552d805a8afa55dea15e8d0fd7ed82b5a81c568913",
     L"java25.msi",L"/quiet /norestart"},
    {L"Prism Launcher",L"PrismLauncher.PrismLauncher",L"github.com",
     L"/PrismLauncher/PrismLauncher/releases/download/12.0.0/PrismLauncher-Windows-MSVC-Setup-12.0.0.exe",
     L"13ec8066b9ac3f05d6a9ed75dbc7614df9153d925a9e2dee2e2a7f9789eb32a1",
     L"PrismSetup.exe",L"/S"}
};
fs::path knownFolder(int id);
fs::path systemFile(const wchar_t *file){
    wchar_t directory[MAX_PATH];
    GetSystemDirectoryW(directory,MAX_PATH);
    return fs::path(directory)/file;
}
bool present(const fs::path &file){
    std::error_code ec;
    return fs::is_regular_file(file,ec);
}
fs::path variable(const wchar_t *name){
    auto value=_wgetenv(name);
    return value?fs::path(value):fs::path();
}
bool jdk25(const fs::path &root){
    if(!root.is_absolute() || !present(root/L"bin/java.exe") || !present(root/L"bin/javac.exe"))return false;
    std::ifstream release(root/L"release");
    bool java=false,x64=false;
    for(std::string row;std::getline(release,row);){
        if(row.starts_with("JAVA_VERSION=\"25.") || row=="JAVA_VERSION=\"25\"") java=true;
        if(row=="OS_ARCH=\"amd64\"" || row=="OS_ARCH=\"x86_64\"") x64=true;
    }
    return java && x64;
}
fs::path findJdk(){
    auto explicitJava=variable(L"HELIXSEED_JAVA25").parent_path().parent_path();
    for(auto root:{explicitJava,variable(L"JAVA_HOME")}) if(jdk25(root))return root;
    wchar_t java[32768];
    DWORD length=SearchPathW(variable(L"PATH").c_str(),L"java.exe",nullptr,32768,java,nullptr);
    if(length && length<32768){
        auto root=fs::path(java).parent_path().parent_path();
        if(jdk25(root))return root;
    }
    for(auto base:{knownFolder(CSIDL_PROGRAM_FILES),knownFolder(CSIDL_LOCAL_APPDATA)/L"Programs"}){
        for(auto vendor:{L"Microsoft",L"Java",L"Eclipse Adoptium",L"Zulu",L"Amazon Corretto",L"BellSoft"}){
            std::error_code ec;
            fs::directory_iterator it(base/vendor,ec);
            for(;!ec && it!=fs::directory_iterator();it.increment(ec))
                if(jdk25(it->path()))return it->path();
        }
    }
    return {};
}
struct Runtime {
    fs::path java;
    bool ready[3]={};
    bool cuda=false, game=false;
    bool missing()const{return !ready[0] || !ready[1] || !ready[2];}
};
Runtime detect(){
    Runtime result;
    result.ready[0]=present(systemFile(L"msvcp140.dll")) && present(systemFile(L"vcruntime140.dll")) &&
                    present(systemFile(L"vcruntime140_1.dll"));
    result.java=findJdk();
    result.ready[1]=!result.java.empty();
    auto prism=variable(L"PRISM_ROOT");
    if(prism.empty())prism=knownFolder(CSIDL_APPDATA)/L"PrismLauncher";
    for(auto version:{L"26.1",L"26.1.1",L"26.1.2",L"26.2",L"26.3",L"26.4",L"26.4.1"}){
        auto name=wstring(L"minecraft-")+version+L"-client.jar";
        if(present(prism/L"libraries/com/mojang/minecraft"/version/name))result.game=true;
    }
    result.ready[2]=result.game || present(prism/L"prismlauncher.exe") ||
        present(knownFolder(CSIDL_LOCAL_APPDATA)/L"Programs/PrismLauncher/prismlauncher.exe") ||
        present(knownFolder(CSIDL_PROGRAM_FILES)/L"PrismLauncher/prismlauncher.exe");
    result.cuda=present(systemFile(L"nvcuda.dll"));
    return result;
}
Runtime runtime;
constexpr UINT RefreshRuntime=WM_APP+3;
