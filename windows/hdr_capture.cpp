// GPU desktop duplication. Never up-convert a legacy BGRA capture to HDR.
#include <windows.h>
#include <dxgi1_6.h>
#include <d3d11.h>
#include <d3dcompiler.h>
#include <wrl/client.h>
#include <cstring>
#include <new>
using Microsoft::WRL::ComPtr;
#define API extern "C" __declspec(dllexport)
#define REQUIRE(x) do { if(FAILED(x)) return false; } while(0)

static const char kernel[]=R"NS(
Texture2D<float4> img:register(t0);
SamplerState bilinear:register(s0);
RWTexture2D<uint> dst:register(u0);
cbuffer Display:register(b0){uint width;uint height;uint hdr;float white;}
float3 pq(float3 light){
    float3 p=pow(saturate(light*0.008),2610.0/16384.0);
    return pow((3424.0/4096.0+2413.0/128.0*p)/(1+2392.0/128.0*p),2523.0/32.0);
}
float3 convert(uint2 pos){
    float3 rgb=img.SampleLevel(bilinear,(float2(pos)+0.5)/float2(width,height),0).rgb;
    float kr,kb;
    if(hdr){
        // Linear scRGB has Rec.709 primaries. Unit white is 80 cd/m².
        rgb=pq(mul(float3x3(.627404,.329283,.043313,
                           .069097,.919540,.011363,
                           .016391,.088013,.895596),rgb));
        kr=.2627; kb=.0593;
    }else{
        // Luminance-preserving shoulder above 75% of the OS SDR reference white.
        rgb=max(rgb,0)*80/max(white,80);
        float lum=dot(rgb,float3(.2126,.7152,.0722));
        if(lum>.75) rgb*=(1-.25*exp(-4*(lum-.75)))/lum;
        rgb=saturate(rgb);
        rgb=lerp(4.5*rgb,1.099*pow(rgb,.45)-.099,step(.018,rgb));
        kr=.2126;kb=.0722;
    }
    float y=dot(rgb,float3(kr,1-kr-kb,kb));
    return float3(y,(rgb.b-y)/(2*(1-kb)),(rgb.r-y)/(2*(1-kr)));
}
uint pack(float2 v){
    uint2 word=(uint2)round(clamp(v,0,1023));
    return (word.x<<6)|(word.y<<22);
}
[numthreads(8,8,1)]
void main(uint3 tid:SV_DispatchThreadID){
    uint2 p=tid.xy*2;
    if(p.x>=width||p.y>=height)return;
    float3 a=convert(p),b=convert(p+uint2(1,0)),c=convert(p+uint2(0,1)),d=convert(p+1);
    dst[uint2(tid.x,p.y)]=pack(64+876*float2(a.x,b.x));
    dst[uint2(tid.x,p.y+1)]=pack(64+876*float2(c.x,d.x));
    dst[uint2(tid.x,height+tid.y)]=pack(512+224*(a.yz+b.yz+c.yz+d.yz));
}
)NS";

struct Session {
    ComPtr<ID3D11Device> dev;
    ComPtr<ID3D11DeviceContext> ctx;
    ComPtr<IDXGIOutputDuplication> duplication;
    ComPtr<ID3D11Texture2D> copy,out,cpu;
    ComPtr<ID3D11ComputeShader> shader;
    ComPtr<ID3D11ShaderResourceView> srv;
    ComPtr<ID3D11UnorderedAccessView> uav;
    ComPtr<ID3D11SamplerState> sampler;
    ComPtr<ID3D11Buffer> parameters;
    unsigned w,h;
    bool received=false;
    bool init(int x,int y,unsigned width,unsigned height,bool test){
        w=width; h=height;
        ComPtr<IDXGIFactory1> factory;
        REQUIRE(CreateDXGIFactory1(IID_PPV_ARGS(&factory)));
        ComPtr<IDXGIAdapter1> adapter;
        ComPtr<IDXGIOutput> output;
        for(UINT a=0;!output;a++){
            REQUIRE(factory->EnumAdapters1(a,adapter.ReleaseAndGetAddressOf()));
            for(UINT i=0;SUCCEEDED(adapter->EnumOutputs(i,output.ReleaseAndGetAddressOf()));i++){
                DXGI_OUTPUT_DESC d{};
                REQUIRE(output->GetDesc(&d));
                if(d.AttachedToDesktop && d.DesktopCoordinates.left==x && d.DesktopCoordinates.top==y)break;
                output.Reset();
            }
        }
        REQUIRE(D3D11CreateDevice(adapter.Get(),D3D_DRIVER_TYPE_UNKNOWN,nullptr,0,nullptr,0,
            D3D11_SDK_VERSION,&dev,nullptr,&ctx));
        if(!test){
            ComPtr<IDXGIOutput5> o;
            REQUIRE(output.As(&o));
            DXGI_FORMAT formats[]={DXGI_FORMAT_R16G16B16A16_FLOAT,DXGI_FORMAT_B8G8R8A8_UNORM};
            REQUIRE(o->DuplicateOutput1(dev.Get(),0,2,formats,&duplication));
            DXGI_OUTDUPL_DESC d{};
            duplication->GetDesc(&d);
            if(d.ModeDesc.Format!=formats[0]||d.Rotation!=DXGI_MODE_ROTATION_IDENTITY)return false;
        }
        ComPtr<ID3DBlob> compiled,errors;
        REQUIRE(D3DCompile(kernel,sizeof(kernel)-1,nullptr,nullptr,nullptr,"main","cs_5_0",
            D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&compiled,&errors));
        REQUIRE(dev->CreateComputeShader(compiled->GetBufferPointer(),compiled->GetBufferSize(),nullptr,&shader));
        D3D11_TEXTURE2D_DESC tex{};
        tex.Width=w/2;tex.Height=h+h/2;tex.ArraySize=tex.MipLevels=tex.SampleDesc.Count=1;
        tex.Format=DXGI_FORMAT_R32_UINT;tex.BindFlags=D3D11_BIND_UNORDERED_ACCESS;
        REQUIRE(dev->CreateTexture2D(&tex,nullptr,&out));
        REQUIRE(dev->CreateUnorderedAccessView(out.Get(),nullptr,&uav));
        tex.BindFlags=0;tex.Usage=D3D11_USAGE_STAGING;tex.CPUAccessFlags=D3D11_CPU_ACCESS_READ;
        REQUIRE(dev->CreateTexture2D(&tex,nullptr,&cpu));
        D3D11_SAMPLER_DESC sd{};
        sd.Filter=D3D11_FILTER_MIN_MAG_LINEAR_MIP_POINT;
        sd.AddressU=sd.AddressV=sd.AddressW=D3D11_TEXTURE_ADDRESS_CLAMP;
        sd.MaxLOD=D3D11_FLOAT32_MAX;
        REQUIRE(dev->CreateSamplerState(&sd,&sampler));
        D3D11_BUFFER_DESC cb{};
        cb.ByteWidth=16;cb.BindFlags=D3D11_BIND_CONSTANT_BUFFER;
        REQUIRE(dev->CreateBuffer(&cb,nullptr,&parameters));
        return true;
    }
    bool store(ID3D11Texture2D* source){
        D3D11_TEXTURE2D_DESC d{};
        source->GetDesc(&d);
        if(d.Format!=DXGI_FORMAT_R16G16B16A16_FLOAT)return false;
        if(!copy){
            d.BindFlags=D3D11_BIND_SHADER_RESOURCE;d.MiscFlags=0;d.CPUAccessFlags=0;d.Usage=D3D11_USAGE_DEFAULT;
            REQUIRE(dev->CreateTexture2D(&d,nullptr,&copy));
            REQUIRE(dev->CreateShaderResourceView(copy.Get(),nullptr,&srv));
        }
        ctx->CopyResource(copy.Get(),source);
        received=true;
        return true;
    }
    bool grab(const void* test){
        if(!duplication){
            if(!test)return false;
            D3D11_TEXTURE2D_DESC d{};
            d.Width=w;d.Height=h;d.SampleDesc.Count=d.MipLevels=d.ArraySize=1;
            d.Format=DXGI_FORMAT_R16G16B16A16_FLOAT;d.BindFlags=D3D11_BIND_SHADER_RESOURCE;
            D3D11_SUBRESOURCE_DATA init{test,w*8,0};
            ComPtr<ID3D11Texture2D> t;
            REQUIRE(dev->CreateTexture2D(&d,&init,&t));
            return store(t.Get());
        }
        DXGI_OUTDUPL_FRAME_INFO info{};
        ComPtr<IDXGIResource> r;
        auto status=duplication->AcquireNextFrame(received?0:350,&info,&r);
        if(status==DXGI_ERROR_WAIT_TIMEOUT)return received;
        REQUIRE(status);
        ComPtr<ID3D11Texture2D> t;
        bool ok=SUCCEEDED(r.As(&t))&&store(t.Get());
        duplication->ReleaseFrame();
        return ok;
    }
    bool frame(unsigned hdr,float white,BYTE* y,unsigned pitch,BYTE* uv,unsigned stride,const void* test){
        if(!grab(test)||pitch<w*2||stride<w*2)return false;
        struct {UINT width,height,hdr;float white;} p{w,h,hdr,white};
        ctx->UpdateSubresource(parameters.Get(),0,nullptr,&p,0,0);
        ctx->CSSetConstantBuffers(0,1,parameters.GetAddressOf());
        ctx->CSSetShader(shader.Get(),nullptr,0);
        ctx->CSSetSamplers(0,1,sampler.GetAddressOf());
        ctx->CSSetShaderResources(0,1,srv.GetAddressOf());
        ctx->CSSetUnorderedAccessViews(0,1,uav.GetAddressOf(),nullptr);
        ctx->Dispatch((w+15)/16,(h+15)/16,1);
        ctx->CopyResource(cpu.Get(),out.Get());
        D3D11_MAPPED_SUBRESOURCE map{};
        REQUIRE(ctx->Map(cpu.Get(),0,D3D11_MAP_READ,0,&map));
        for(UINT i=0;i<h+h/2;i++)
            memcpy(i<h?y+i*pitch:uv+(i-h)*stride,static_cast<BYTE*>(map.pData)+i*map.RowPitch,w*2);
        ctx->Unmap(cpu.Get(),0);
        return true;
    }
};

API Session* ns_open(int x,int y,unsigned w,unsigned h,int test){
    if(w<2||h<2||w%2||h%2||w>8192||h>8192)return nullptr;
    auto s=new(std::nothrow) Session();
    if(s&&s->init(x,y,w,h,test))return s;
    delete s;return nullptr;
}
API int ns_frame(Session* s,unsigned hdr,float white,BYTE* y,unsigned pitch,BYTE* uv,unsigned stride,const void* test){
    return s&&s->frame(hdr,white,y,pitch,uv,stride,test);
}
API void ns_close(Session* s){delete s;}

