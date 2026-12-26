// Read the current dump's course data. No course coordinates or textures in the package.
#pragma once
#include <stdbool.h>
#include <math.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include "duo_abi.h"

extern size_t ZSTD_decompress(void *, size_t, const void *, size_t);
typedef struct { const uint8_t *p; size_t n; bool be; } Bytes;

static Bytes slice(Bytes b, size_t i, size_t n) {
    if (i > b.n || n > b.n-i) return (Bytes){0};
    return (Bytes){b.p+i,n,b.be};
}
static uint32_t word(Bytes b, size_t i) {
    uint32_t x;
    if (!slice(b,i,4).p) return 0;
    memcpy(&x,b.p+i,4);
    return b.be ? __builtin_bswap32(x) : x;
}
static const char *cstring(Bytes b, size_t i) {
    if (i >= b.n || !memchr(b.p+i,0,b.n-i)) return "";
    return (const char *)b.p+i;
}
static inline Bytes unpack(const duo_host *h, const char *path, size_t cap) {
    size_t n = h->rom(h->ctx,path,0,NULL,0);
    if (!n || n > cap) return (Bytes){0};
    uint8_t *src = malloc(n), *dst = malloc(cap);
    size_t size = 0;
    if (src && dst && h->rom(h->ctx,path,0,src,n) == n) size = ZSTD_decompress(dst,cap,src,n);
    free(src);
    if (!size || size > cap) { free(dst); return (Bytes){0}; }
    return (Bytes){dst,size,dst[0]=='B' && size >= 2 && dst[1]=='Y'};
}

// Only little-endian SARC and the two BYML byte orders used by the game.
static Bytes member(Bytes arc, unsigned i, const char **name) {
    unsigned count = word(arc,26)&65535;
    if (i >= count || !slice(arc,32,16*count+8).p) return (Bytes){0};
    unsigned node = 32+16*i, a = word(arc,node+8), b = word(arc,node+12);
    *name = cstring(arc,40+16*count+4*(word(arc,node+4)&0xffffff));
    return slice(arc,(size_t)word(arc,12)+a,b-a);
}
static Bytes lookup(Bytes arc, const char *kind, const char *id) {
    char wanted[256];
    snprintf(wanted,sizeof wanted,"Gyml/%s/%s.game__%s.bgyml",kind,id,kind);
    for (unsigned i=0; i<(word(arc,26)&65535); ++i) {
        const char *name = "";
        Bytes b = member(arc,i,&name);
        if (!strcmp(name,wanted)) return b;
    }
    return (Bytes){0};
}
static const char *by_string(Bytes b, size_t base, unsigned i) {
    return cstring(b,base+word(b,base+4+4ull*i));
}
static uint32_t field(Bytes b, size_t obj, const char *key, int type) {
    if (!obj || !slice(b,obj,4).p || b.p[obj]!=0xc1) return 0;
    unsigned n = b.be ? word(b,obj)&0xffffff : word(b,obj)>>8;
    if (n>256 || !slice(b,obj+4,8*n).p) return 0;
    for (size_t j=obj+4; j<obj+4+8*n; j+=8) {
        unsigned idx = b.be ? word(b,j)>>8 : word(b,j)&0xffffff;
        if (b.p[j+3]==type && !strcmp(key,by_string(b,word(b,4),idx))) return word(b,j+4);
    }
    return 0;
}
static float number(Bytes b, unsigned obj, const char *key) {
    uint32_t v = field(b,obj,key,0xd2);
    float x;
    memcpy(&x,&v,4);
    return x;
}
static const char *property(Bytes b, unsigned obj, const char *key) {
    return by_string(b,word(b,8),field(b,obj,key,0xa0));
}
static unsigned child(Bytes b, const char *key) { return field(b,word(b,12),key,0xc1); }

typedef struct {
    char id[96];
    float x,z,cosine,sine,scale;
    unsigned width,height;
    bool rotate;
} Course;

// Match the starting grid to the nearest supported circuit. Connecting routes
// can share a grid, so the board also checks the live field against the map.
static bool course_info(Bytes arc, Bytes world, float x, float z, Course *out) {
    const char prefix[] = "Gyml/PreloadCourseGParam/";
    float best = 65*65, second = INFINITY;
    char id[96] = "";
    if (!slice(arc,0,32).p || memcmp(arc.p,"SARC",4) || !world.be) return false;
    for (unsigned i=0; i<(word(arc,26)&65535); ++i) {
        const char *name = "";
        Bytes b = member(arc,i,&name);
        if (strncmp(name,prefix,sizeof prefix-1)) continue;
        name += sizeof prefix-1;
        if (strncmp(name,"Race_",5)) continue;
        size_t len = strcspn(name,".");
        if (!len || len>=sizeof id) continue;
        unsigned p = child(b,"Position");
        if (!p) continue;
        float dx = x-number(b,p,"X"), dz = z-number(b,p,"Z"), d = dx*dx+dz*dz;
        if (d>=best) { second = fminf(second,d); continue; }
        second = best;
        best = d;
        memcpy(id,name,len);
        id[len]=0;
    }
    if (strncmp(id,"Race_",5) || best>=second || strspn(id,"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_")!=strlen(id)) return false;
    Bytes config = lookup(arc,"CourseGParam",id);
    const char *parent = property(config,word(config,12),"WorldTransformParentFile");
    if (!*parent) return false;
    size_t root = word(world,12);
    unsigned n = word(world,root)&0xffffff;
    if (!n || n>16384 || !slice(world,root,4+((n+3)&~3u)+4*n).p || world.p[root]!=0xc0) return false;
    unsigned stage = 0;
    for (unsigned i=0; i<n; ++i) {
        unsigned obj = word(world,root+4+((n+3)&~3u)+4*i);
        if (!strcmp(property(world,obj,"Resource"),parent)) { stage=obj; break; }
    }
    if (!stage) return false;
    char key[112];
    snprintf(key,sizeof key,"MiniMap_%s",id);
    Bytes map = lookup(arc,"MiniMapCourseGParam",key);
    unsigned pos=child(map,"CamPos"), rot=child(map,"CamRot"), size=child(map,"TexSize");
    float span=number(map,word(map,12),"CamSizeX");
    if (!pos || !rot || !size || !(span>0) || !isfinite(span)) return false;
    float angle=number(world,stage,"Rotation_y");
    if (cosf(number(world,stage,"Rotation_z"))<0) angle=(float)M_PI-angle;
    float u=number(map,pos,"X"), v=number(map,pos,"Z");
    Course c = {0};
    c.x=number(world,stage,"Position_x")+cosf(angle)*u+sinf(angle)*v;
    c.z=number(world,stage,"Position_z")-sinf(angle)*u+cosf(angle)*v;
    angle+=number(map,rot,"Y")*((float)M_PI/180);
    c.rotate=number(map,word(map,12),"PaneRot")==90;
    if (c.rotate) angle-=(float)M_PI/2;
    c.cosine=cosf(angle);
    c.sine=sinf(angle);
    c.width=field(map,size,"X",0xd1);
    c.height=field(map,size,"Y",0xd1);
    if (!c.width || c.width>2048 || !c.height || c.height>2048) return false;
    c.scale=c.width/(span*fmaxf(c.width,c.height));
    if (!isfinite(c.x+c.z+angle+c.scale)) return false;
    strcpy(c.id,id);
    *out=c;
    return true;
}
