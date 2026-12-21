#pragma once

// Generation needs the mineshaft's vertical offset, not its blocks. Reproduce
// the bounding boxes and random draws up through the placement of the last
// piece. Both variants use the same unshifted layout and RNG state.
namespace shaft264 {
struct Box { int x,y,z,X,Y,Z; };
enum Direction { North,South,West,East };

struct Layout {
    uint64_t state;
    std::vector<Box> pieces;
    Box bounds;
    struct Link { unsigned index; int next; };
    std::vector<Link> links;
    int head[256];

    int draw(int n) { return int(native_java_next_int_exact(state,unsigned(n))); }

    bool append(const Box &b) {
        // Entrances are within 80 blocks of the room and no piece extends
        // another 20 blocks. Index all touched 16x16 cells, including
        // the far end of corridors crossing two cell boundaries.
        int x0=(b.x+128)/16, x1=(b.X+128)/16;
        int z0=(b.z+128)/16, z1=(b.Z+128)/16;
        for (int z=z0;z<=z1;z++) for (int x=x0;x<=x1;x++)
            for (int j=head[z*16+x];j>=0;j=links[j].next) {
                const auto &p=pieces[links[j].index];
                if (p.x<=b.X && p.X>=b.x && p.z<=b.Z && p.Z>=b.z && p.y<=b.Y && p.Y>=b.y)
                    return false;
            }
        for (int z=z0;z<=z1;z++) for (int x=x0;x<=x1;x++) {
            auto &first=head[z*16+x];
            links.push_back({unsigned(pieces.size()),first});
            first=int(links.size())-1;
        }
        pieces.push_back(b);
        bounds.x=std::min(bounds.x,b.x);
        bounds.y=std::min(bounds.y,b.y);
        bounds.z=std::min(bounds.z,b.z);
        bounds.X=std::max(bounds.X,b.X);
        bounds.Y=std::max(bounds.Y,b.Y);
        bounds.Z=std::max(bounds.Z,b.Z);
        return true;
    }

    void extend(const Box &b,int y,Direction d,int depth,int inset=0) {
        switch (d) {
            case North: add(b.x+inset,y,b.z-1,d,depth); break;
            case South: add(b.x+inset,y,b.Z+1,d,depth); break;
            case West: add(b.x-1,y,b.z+inset,d,depth); break;
            case East: add(b.X+1,y,b.z+inset,d,depth); break;
        }
    }

    void add(int x,int y,int z,Direction d,int depth) {
        if (depth>8 || std::abs(x)>80 || std::abs(z)>80) return;
        ++depth;
        int choice=draw(100);
        bool alongZ=d==North || d==South;
        if (choice>=80) {
            int height=draw(4)==0?6:2;
            x-=alongZ?1:d==West?4:0;
            z-=alongZ?(d==North?4:0):1;
            const Box b{x,y,z,x+4,y+height,z+4};
            if (!append(b)) return;
            for (auto side:{North,South,West,East})
                if ((int(side)^1)!=int(d)) extend(b,y,side,depth,1);
            if (height==6)
                for (auto side:{North,West,East,South})
                    if (native_java_next_bits(state,1)) extend(b,y+4,side,depth,1);
            return;
        }
        bool stairs=choice>=70;
        int length=stairs?9:5*(draw(3)+2);
        Box b;
        for (;;length-=5) {
            if (length<=0) return;
            int span=length-1;
            b={x-(d==West?span:0),y-(stairs?5:0),z-(d==North?span:0),
               x+(alongZ?2:d==East?span:0),y+2,z+(alongZ?(d==South?span:0):2)};
            if (append(b)) break;
            if (stairs) return;
        }
        if (stairs) {
            extend(b,b.y,d,depth);
            return;
        }
        // Spider selection consumes a draw only on rail-free corridors.
        if (draw(3)!=0) draw(23);
        int turn=draw(4);
        int nextY=y-1+draw(3);
        if (turn<2) extend(b,nextY,d,depth);
        else if (alongZ) add(turn==2?b.x-1:b.X+1,nextY,d==North?b.z:b.Z-3,turn==2?West:East,depth);
        else add(d==West?b.x:b.X-3,nextY,turn==2?b.z-1:b.Z+1,turn==2?North:South,depth);
        if (depth>=8) return;
        for (int i=3;i+3<length;i+=5) {
            int side=draw(5);
            if (side>1) continue;
            if (alongZ) add(side?b.X+1:b.x-1,y,b.z+i,side?East:West,depth+1);
            else add(b.x+i,y,side?b.Z+1:b.z-1,side?South:North,depth+1);
        }
    }

    void build(uint64_t feature) {
        state=feature;
        native_java_next_bits(state,26);
        native_java_next_bits(state,27);
        pieces.clear();
        links.clear();
        std::fill_n(head,256,-1);
        // X,Z are relative to the starting room's northwest corner (+2,+2).
        const Box room{0,50,0,7+draw(6),54+draw(6),7+draw(6)};
        bounds=room;
        append(room);
        for (auto side:{North,South,West,East}) {
            int span=(side==North || side==South ? room.X : room.Z)+1;
            for (int p=0;p<span;p+=4) {
                p+=draw(span);
                if (p+3>span) break;
                extend(room,51+draw(room.Y-53),side,0,p);
            }
        }
    }

    int normalY() const {
        int top=bounds.Y-bounds.y+1-64+1;
        uint64_t rng=state;
        if (top<53) top+=int(native_java_next_int_exact(rng,53-top));
        return 50+top-bounds.Y;
    }

    static int center(int low,int high) { return low+(high-low+1)/2; }
};

inline bool bit(const unsigned *mask,int y) {
    unsigned i=unsigned(y+64)>>2;
    return i<97 && (mask[i/32]&(1u<<(i%32)));
}
inline bool all(const unsigned *mask) {
    return (mask[0]&mask[1]&mask[2])==~0u && (mask[3]&1u);
}
inline bool any(const unsigned *mask) {
    return mask[0] || mask[1] || mask[2] || mask[3];
}
inline bool all_above(const unsigned *mask,int y) {
    if (y< -64 || y>319) return false;
    unsigned quart=unsigned(y+64)>>2;
    unsigned word=quart/32;
    if ((mask[word] | ((1u<<(quart%32))-1))!=~0u) return false;
    for (++word;word<3;++word)
        if (mask[word]!=~0u) return false;
    return mask[3]&1u;
}
} // namespace shaft264
