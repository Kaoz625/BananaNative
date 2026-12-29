"""Run the Vulkan buffer/texture transfer code against byte-addressed host buffers."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

DM = Path(__file__).resolve().parents[2]


class BufferTexture(unittest.TestCase):
    @unittest.skipUnless(shutil.which("cc"), "needs a C compiler")
    def test_strides_layers_and_padding(self):
        src = (DM / "gfx/vk_android/vka_exec.c").read_text()
        transfer = src[src.index("static void bt_repack("):src.index("// A scaled or mirrored depth copy")]
        code = r"""
#include <assert.h>
#include <stdatomic.h>
#include <vulkan/vulkan_core.h>
#include "nvn_obj.h"
#define VRED(...)
#define VRED_ONCE(...)
typedef struct { unsigned bw,bh,bpb; } vka_fmt;
typedef struct { vka_fmt f; unsigned samples,depth,layers,w,h,format; nvn_texdesc d; VkImage img; } vka_img;
typedef struct { VkBuffer buf; uint8_t *ptr; uint64_t off; } vka_span;
static vka_img image;
static struct { int64_t copy_stride, copy_img_stride; } S;
static int g_cb, g_stat_ops, calls, barriers, marks, images, fail;
static uint8_t guest[65536], scratch[65536], pixels[65536], marked[65536];
static vka_img *vka_tex_get(const tex_t *t, int cb) { return &image; }
#define vka_tex_own(...) 1
#define vka_tex_soft_copy(...)
#define vka_img_lv(...) 1
#define copy_d24s8(...) assert(0)
#define copy_aspect(...) VK_IMAGE_ASPECT_COLOR_BIT
#define vka_img_written_lv(...)
#define level_size(im,lv,wout,hout) do { *wout=image.w; *hout=image.h; } while(0)
#define vka_barrier(cb) barriers++
static void vka_tex_gw_opaque(uint64_t a, uint64_t n) {
    assert(a+n<=sizeof guest); memset(marked+a,1,n); marks++;
}
static uint64_t vka_addr_run_need(uint64_t a,uint64_t n,VkBuffer *b,VkDeviceSize *o,const char *why) {
    assert(a+n<=sizeof guest); *b=(VkBuffer)guest; *o=a; return n;
}
static int vka_scratch(size_t n,size_t al,vka_span *s) {
    assert(n+al<=sizeof scratch);
    *s=(vka_span){(VkBuffer)scratch,scratch+al,al};
    return !fail;
}
static void buffers(int cb,VkBuffer a,VkBuffer b,uint32_t n,const VkBufferCopy *r) {
    assert(n && n<=64); calls++;
    for (unsigned i=0;i<n;i++) memcpy((uint8_t*)b+r[i].dstOffset,(uint8_t*)a+r[i].srcOffset,r[i].size);
}
static void transfer_image(VkBuffer b,uint32_t n,const VkBufferImageCopy *r,int upload) {
    assert(n==1); images++;
    assert(r->imageOffset.x+r->imageExtent.width<=image.w && r->imageOffset.y+r->imageExtent.height<=image.h);
    unsigned bw=image.f.bw, bh=image.f.bh, bytes=image.f.bpb;
    unsigned width=(r->imageExtent.width+bw-1)/bw*bytes;
    unsigned rows=(r->imageExtent.height+bh-1)/bh;
    unsigned row=r->bufferRowLength?r->bufferRowLength/bw*bytes:width;
    unsigned img=row*(r->bufferImageHeight?r->bufferImageHeight/bh:rows);
    unsigned first=r->imageSubresource.baseArrayLayer+r->imageOffset.z;
    unsigned nz=r->imageSubresource.layerCount*r->imageExtent.depth;
    assert(r->bufferOffset%4==0 && r->bufferOffset%bytes==0);
    if(image.depth>1) assert(r->imageSubresource.layerCount==1 && !r->imageSubresource.baseArrayLayer);
    else assert(r->imageExtent.depth==1 && !r->imageOffset.z);
    for(unsigned z=0;z<nz;z++) for(unsigned y=0;y<rows;y++) {
        uint8_t *p=pixels+((first+z)*rows+y)*width;
        uint8_t *g=(uint8_t*)b+r->bufferOffset+z*img+y*row;
        if(upload) memcpy(p,g,width); else memcpy(g,p,width);
    }
}
static void upload(int cb,VkBuffer b,VkImage im,int layout,uint32_t n,const VkBufferImageCopy *r) {transfer_image(b,n,r,1);}
static void download(int cb,VkImage im,int layout,VkBuffer b,uint32_t n,const VkBufferImageCopy *r) {transfer_image(b,n,r,0);}
static struct { __typeof__(buffers) *vkCmdCopyBuffer; __typeof__(upload) *vkCmdCopyBufferToImage;
    __typeof__(download) *vkCmdCopyImageToBuffer; } vk={buffers,upload,download};
""" + transfer + r"""
static void check(unsigned layers,int volume,unsigned off,unsigned row,unsigned stride,int bc) {
    tex_t tex={0};
    image=(vka_img){.w=7,.h=5,.depth=volume?layers+2:1,.layers=volume?1:layers+2,
        .f=bc?(vka_fmt){4,4,8}:(vka_fmt){1,1,1}};
    p_copy_b2t c={.tex=&tex,.src=off,.r={.width=7,.height=5,.depth=layers,.zoffset=2}};
    S.copy_stride=row; S.copy_img_stride=stride;
    unsigned width=bc?16:7, rows=bc?2:5;
    memset(pixels,0,sizeof pixels); memset(guest,0xcc,sizeof guest);
    memset(marked,0,sizeof marked);
    calls=images=barriers=marks=0;
    for(unsigned z=0;z<layers;z++) for(unsigned y=0;y<rows;y++)
        memset(guest+off+z*stride+y*row,z+y+1,width);
    uint8_t expected[sizeof guest]; memcpy(expected,guest,sizeof guest);
    copy_bt(&c,1);
    assert(images==1);
    for(unsigned z=0;z<layers;z++) for(unsigned y=0;y<rows;y++)
        assert(!memcmp(pixels+((z+2)*rows+y)*width,guest+off+z*stride+y*row,width));
    memset(guest,0xcc,sizeof guest); memset(scratch,0xaa,sizeof scratch);
    copy_bt(&c,0);
    assert(images==2 && !memcmp(guest,expected,sizeof guest));
    assert(marks>0 && marks<=64);
    for(unsigned j=0;j<sizeof guest;j++) {
        if(expected[j]!=0xcc) assert(marked[j]);
        if(layers*rows<=64 && expected[j]==0xcc) assert(!marked[j]);
    }
    if(off==1 && row==width && stride==rows*row) assert(calls==2 && barriers==4);
    if(off==1 && layers==129 && row==9) assert(calls==22);
    if (bc) {
        // 7x5 reaches both edges. Cutting the same region short is invalid.
        c.r.width=6; copy_bt(&c,1); c.r.width=7;
        c.r.height=3; copy_bt(&c,0); c.r.height=5;
        c.r.xoffset=1; c.r.width=6; copy_bt(&c,1); c.r.xoffset=0; c.r.width=7;
        c.r.yoffset=1; c.r.height=4; copy_bt(&c,0); c.r.yoffset=0; c.r.height=5;
        assert(images==2);
    }
    c.r.depth=-1; copy_bt(&c,0); assert(images==2);
    c.r.depth=layers+1; copy_bt(&c,0); assert(images==2);
    c.r.depth=layers; S.copy_stride=-1; copy_bt(&c,1); assert(images==2);
    S.copy_stride=width-1; copy_bt(&c,0); assert(images==2);
    S.copy_stride=row; S.copy_img_stride=INT64_MAX;
    if(layers>=4) { copy_bt(&c,1); assert(images==2); }
    S.copy_img_stride=stride; fail=1; c.src=1; copy_bt(&c,1); assert(images==2); fail=0;
}
static void kept_upload(void) {
    // The recorded strides belong to the snapshot even if replay changed them.
    union { uint64_t align; uint8_t bytes[sizeof(p_copy_b2t)+sizeof(tex_t)+sizeof(p_copy_kept)+8]; } record={0};
    p_copy_b2t *c=(p_copy_b2t *)record.bytes;
    tex_t tex={0};
    *c=(p_copy_b2t){.tex=&tex,.flags=DM_COPY_KEPT,.r={.width=7,.height=5,.depth=65}};
    p_copy_kept *k=(p_copy_kept *)copy_kept(c);
    *k=(p_copy_kept){.data=guest,.n=64*48+4*9+7,.row=9,.img=48};
    image=(vka_img){.w=7,.h=5,.depth=1,.layers=65,.f={1,1,1}};
    S.copy_stride=3; S.copy_img_stride=0; images=calls=0;
    for(unsigned i=0;i<k->n;i++) guest[i]=(uint8_t)(i*13);
    copy_bt(c,1);
    assert(images==1 && !calls);
    for(unsigned z=0;z<65;z++) for(unsigned y=0;y<5;y++)
        assert(!memcmp(pixels+(z*5+y)*7,guest+z*48+y*9,7));
    k->n--; copy_bt(c,1); assert(images==1);
}
static void rounded_region(void) {
    // 4x4 on a 2x2 or 1x1 mip names its one block and is cut to the mip. A region over a block the mip does not have is refused.
    tex_t tex={0};
    p_copy_b2t c={.tex=&tex,.src=8,.r={.width=4,.height=4,.depth=1}};
    S.copy_stride=S.copy_img_stride=0;
    for(unsigned size=1;size<=3;size++) {
        image=(vka_img){.w=size,.h=size,.depth=1,.layers=1,.f={4,4,8}};
        images=0; memset(pixels,0,sizeof pixels); memset(guest,0xcc,sizeof guest);
        for(unsigned i=0;i<8;i++) guest[8+i]=(uint8_t)(i+1);
        copy_bt(&c,1); assert(images==1 && !memcmp(pixels,guest+8,8));
        memset(guest,0xcc,sizeof guest);
        copy_bt(&c,0); assert(images==2 && !memcmp(pixels,guest+8,8) && guest[7]==0xcc && guest[16]==0xcc);
        c.r.width=5; copy_bt(&c,1); c.r.width=8; copy_bt(&c,1); c.r.width=4;
        c.r.height=8; copy_bt(&c,0); c.r.height=4;
        c.r.xoffset=4; copy_bt(&c,1); c.r.xoffset=0;
        assert(images==2);
    }
    // No rounding for a format without blocks.
    image=(vka_img){.w=2,.h=2,.depth=1,.layers=1,.f={1,1,1}};
    copy_bt(&c,1); assert(images==2);
}
int main(void) {
    kept_upload();
    rounded_region();
    check(129,0,4,7,35,0);
    check(129,0,1,9,47,0);
    check(65,0,1,7,35,0);
    check(64,0,8,24,72,1);
    check(5,1,8,24,72,1);
    check(4,1,4,9,47,0);
    check(1,0,4,9,45,0);
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "transfer"
            subprocess.run(["cc", "-std=gnu11", "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                            "-I", DM / "third_party/vulkan-headers/include", "-I", DM / "gfx/nvn",
                            "-I", DM / "gfx/nvn/include", "-x", "c", "-", "-o", exe],
                           input=code, text=True, check=True, timeout=60)
            subprocess.run([exe], check=True, timeout=30)

    @unittest.skipUnless(shutil.which("cc"), "needs a C compiler")
    def test_prepare_barrier(self):
        src = (DM / "gfx/vk_android/vka_exec.c").read_text()
        start = src.index("    vka_barrier(g_cb);", src.index("    vka_enc_start(g_cb);"))
        block = src[start:src.index("    vka_draw_sub_begin(", start)]
        code = r"""
#include <assert.h>
#include <stdint.h>
static int encoded, calls, barriers, crumb, uploads, xp, g_t_prep;
#define VKA_ENV(name, fallback) xp
#define vka_enc_total() ((uint64_t)calls)
#define vka_enc_on() encoded
#define vka_barrier(cb) do { barriers++; calls++; } while(0)
#define vka_crumb(cb, op, k) do { calls += crumb; } while(0)
#define vka_tex_prepare(cb, fence, cont) do { if (!cont) calls += uploads; } while(0)
#define now_ns() 0
static void record(int cont) {
""" + block + r"""
}
int main(void) {
    for (int mask=0; mask<32; mask++) {
        encoded=mask&1; uploads=!!(mask&2); crumb=!!(mask&4); xp=mask&8;
        int cont=mask&16;
        barriers=0; record(cont);
        assert(barriers == (cont || (encoded && !uploads && !crumb && !xp) ? 1 : 2));
    }
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "barriers"
            subprocess.run(["cc", "-std=c11", "-x", "c", "-", "-o", exe],
                           input=code, text=True, check=True, timeout=60)
            subprocess.run([exe], check=True, timeout=30)
