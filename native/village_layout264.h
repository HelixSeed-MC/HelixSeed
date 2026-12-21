#pragma once
#include <atomic>
#include <future>
#include <thread>

// Mechanical replay of Java 26.4's five standard village pools. All extracted
// links have zero selection/placement priority, so a FIFO queue is exact.
// The caller supplies the Java feature RNG state and a batched WORLD_SURFACE_WG
// implementation. No terrain estimate is used in collision tests.
namespace layout264 {
struct Pool { int first, count, fallback, terrain; };
struct Template {
    int width, height, depth, expanded, rigid, first, count, buildings;
    int tags, chestX, chestZ;
};
struct Link { int x,y,z, front,top,rollable, name,target,pool; };
#include "village_layout264.inc"

struct Column { uint64_t seed; int32_t x,z; };
static_assert(sizeof(Column)==16);
struct Start {
    uint64_t seed, state;
    int x,z,style;
};

struct Box {
    int x0,y0,z0,x1,y1,z1;
    bool contains(int x,int y,int z) const {
        return x>=x0 && x<=x1 && z>=z0 && z<=z1 && y>=y0 && y<=y1;
    }
    bool fits(const Box &b) const {
        return contains(b.x0,b.y0,b.z0) && contains(b.x1,b.y1,b.z1);
    }
    bool overlaps(const Box &b) const {
        return b.x1>=x0 && b.x0<=x1 && b.z1>=z0 && b.z0<=z1 && b.y1>=y0 && b.y0<=y1;
    }
};
static constexpr int steps[][3]={{0,-1,0},{0,1,0},{0,0,-1},{0,0,1},{-1,0,0},{1,0,0}};

inline void rotate(int &x,int &z,int rot) {
    if (rot&1) std::swap(x,z);
    if (rot==1 || rot==2) x=-x;
    if (rot>=2) z=-z;
}
inline Link oriented(Link a,int rot) {
    static constexpr int directions[][6]={
        {0,1,2,3,4,5},{0,1,5,4,2,3},{0,1,3,2,5,4},{0,1,4,5,3,2}
    };
    rotate(a.x,a.z,rot);
    // Feature elements supply an unrotated DOWN/SOUTH connector with no name.
    if(a.name) {
        a.front=directions[rot][a.front];
        a.top=directions[rot][a.top];
    }
    return a;
}

struct Piece {
    int id,rotation,x,z,space;
    Box box;
#ifdef HELIX_NEIGHBOR_TERRAIN
    int groundDelta=1;
#endif
    Piece(int id,int rot,int x,int y,int z,int space,bool center=false)
        : id(id),rotation(rot),x(x),z(z),space(space) {
        const auto &p=pieces[id];
        int dx=p.width-1,dz=p.depth-1;
        rotate(dx,dz,rot);
        box={x+std::min(0,dx), y, z+std::min(0,dz), x+std::max(0,dx),
             y+(center?p.height:p.expanded)-1, z+std::max(0,dz)};
    }
};

// The stack of activations for a single layout is shallow, but a queue can
// contain many houses. Keep stable integer indices across vector growth.
struct Village {
    Start start;
#ifdef HELIX_NEIGHBOR_TERRAIN
    struct Junction { int x,y,z; };
    std::vector<Junction> junctions;
#endif
    std::vector<Piece> placed;
    size_t cursor=0;
    Box bounds{};
    int matches=0;

    uint32_t pick(uint32_t n) { return native_java_next_int_exact(start.state,n); }
    template<class T> void shuffle(T *a,int n) {
        for(int i=n;i>1;--i) std::swap(a[i-1],a[pick(i)]);
    }
    void order(int *indices,int n) {
        for(int i=0;i<n;++i) indices[i]=i;
        shuffle(indices,n);
    }
    void begin(const Start &s,std::vector<Column> &requests) {
        start=s;
        const int rot=pick(4);
        const auto &pool=pools[centers[s.style]];
        const int id=draws[pool.first+pick(pool.count)];
        placed.reserve(128);
        placed.emplace_back(id,rot,s.x,0,s.z,-1,true);
        const Box &b=placed[0].box;
        const int cx=int((int64_t(b.x0)+b.x1)/2),cz=int((int64_t(b.z0)+b.z1)/2);
        requests.push_back({s.seed,cx,cz});
        bounds={cx-80,0,cz-80,cx+80,0,cz+80};
    }
    void center(int h) {
        auto &b=placed[0].box;
        b.y0+=h-1; b.y1+=h-1;
        bounds.y0=std::max(-64,h-80);
        bounds.y1=std::min(319,h+80);
    }
    bool fits(const Piece &child) const {
        // With integer boxes, deflating by .25 before testing the unoccupied
        // shape is equivalent to inclusive integer containment/disjointness.
        const int space=child.space;
        if (!(space<0?bounds:placed[space].box).fits(child.box)) return false;
        for(const auto &prior:placed)
            if(prior.space==space && prior.box.overlaps(child.box)) return false;
        return true;
    }

    static bool needsHeight(const Template &p,const Pool &pool,int depth) {
        const auto &fallback=pools[pool.fallback];
        return (depth<6 && pool.count && (!p.rigid || pool.terrain)) ||
               (fallback.count && (!p.rigid || fallback.terrain));
    }

    // All heights a piece could request are known before consuming any draws.
    // The full level is sampled together, even though its parents are visited in
    // different random orders. Each link retains its original index.
    void request(const Piece &parent,int depth,std::vector<Column> &requests) const {
        const auto &p=pieces[parent.id];
        for(int i=0;i<p.count;i++) {
            const Link a=oriented(links[p.first+i],parent.rotation);
            if(needsHeight(p,pools[a.pool],depth))
                requests.push_back({start.seed,parent.x+a.x,parent.z+a.z});
        }
    }

    bool attach(const Piece &parent,int parentIndex,const Link &a,int depth,int height) {
        const auto &pool=pools[a.pool], &fallback=pools[pool.fallback];
        const int n=depth==6 ? 0 : pool.count;
        if(n+fallback.count==0) return false;
        uint16_t choices[maxDraws];
        std::copy_n(draws+pool.first,n,choices);
        shuffle(choices,n);
        std::copy_n(draws+fallback.first,fallback.count,choices+n);
        shuffle(choices+n,fallback.count);
        const auto &delta=steps[a.front];
        const int x=parent.x+a.x+delta[0],y=parent.box.y0+a.y+delta[1],z=parent.z+a.z+delta[2];
        const int space=parent.box.contains(x,y,z) ? parentIndex : parent.space;
        for(int entry=0;entry<n+fallback.count;entry++) {
            const int id=choices[entry];
            if(!id) break;
            const auto &target=pieces[id];
            int rotations[4];
            order(rotations,4);
            for(int rot:rotations) {
                int indices[maxLinks];
                order(indices,target.count);
                for(int j=0;j<target.count;j++) {
                    const Link b=oriented(links[target.first+indices[j]],rot);
                    if(a.front!=(b.front^1) || (!a.rollable && a.top!=b.top) ||
                            (b.name && b.name!=a.target)) continue;
                    const int ground=pieces[parent.id].rigid && target.rigid ? y : height;
                    const Piece child(id,rot,x-b.x,ground-b.y,z-b.z,space);
                    if(!fits(child)) continue;
                    placed.push_back(child);
#ifdef HELIX_NEIGHBOR_TERRAIN
                    // JigsawPlacement records both ends, including road junctions.
                    int dy=a.y-b.y+delta[1];
                    int gd=target.rigid?parent.groundDelta-dy:1;
                    placed.back().groundDelta=gd;
                    int level=pieces[parent.id].rigid ? parent.box.y0+a.y :
                              target.rigid ? child.box.y0+b.y : height+dy/2;
                    junctions.push_back({x,level-a.y+parent.groundDelta,z});
                    junctions.push_back({parent.x+a.x,level-b.y+gd,parent.z+a.z});
#endif
                    matches|=target.buildings;
                    return true;
                }
            }
        }
        return false;
    }

    void advance(int depth,const int32_t *heights,int wanted) {
        const size_t end=placed.size();
        for(;cursor<end;++cursor) {
            const Piece parent=placed[cursor];
            const auto &p=pieces[parent.id];
            int indices[maxLinks], h[maxLinks];
            order(indices,p.count);
            for(int i=0;i<p.count;++i)
                h[i]=needsHeight(p,pools[links[p.first+i].pool],depth) ? *heights++ : 0;
            for(int i=0;i<p.count;++i) {
                const int k=indices[i];
                const Link link=oriented(links[p.first+k],parent.rotation);
                attach(parent,int(cursor),link,depth,h[k]);
                if(matches&wanted) return;
            }
        }
    }
};

// Within a depth each village owns its RNG, pieces and slice of the height
// array. Join before requesting the next depth, preserving every draw and
// the original output order. Small layout batches stay on the calling thread.
template<class Work>
void parallel_villages(size_t count, Work visit) {
    if (count < 32) {
        for (size_t i=0;i<count;++i) visit(i);
        return;
    }
    const size_t lanes=std::min<size_t>({8, std::thread::hardware_concurrency(), (count+15)/16});
    std::atomic<size_t> cursor{0};
    auto process=[&] {
        for (;;) {
            size_t i=cursor.fetch_add(4,std::memory_order_relaxed);
            if (i>=count) break;
            const size_t stop=std::min(count,i+4);
            for (;i<stop;++i) visit(i);
        }
    };
    std::vector<std::future<void>> workers;
    for (size_t i=1;i<lanes;++i) {
        try {
            workers.emplace_back(std::async(std::launch::async,process));
        } catch (const std::system_error &) {
            break; // The calling thread can always drain the remaining work.
        }
    }
    process();
    for (auto &worker:workers) worker.get();
}

template<class Sample>
bool evaluate(const std::vector<Start> &starts,int wanted,Sample sample,std::vector<int> &result,
              std::vector<Village> *completed=nullptr) {
    std::vector<Village> villages(starts.size());
    std::vector<Column> requests;
    std::vector<int32_t> heights;
    std::vector<size_t> offsets(starts.size());
    for(size_t i=0;i<starts.size();++i) villages[i].begin(starts[i],requests);
    for(int depth=0;depth<=6;depth++) {
        bool active=false;
        for(size_t i=0;i<villages.size();++i) {
            auto &v=villages[i];
            if((v.matches&wanted) || v.cursor==v.placed.size()) continue;
            active=true;
            offsets[i]=requests.size();
            for(size_t j=v.cursor;j<v.placed.size();j++) v.request(v.placed[j],depth,requests);
        }
        if(!active) break;
        // A sentinel keeps the pointer valid for levels with no height queries.
        heights.resize(requests.size()+1);
        if(!requests.empty() && !sample(requests.data(),heights.data(),int(requests.size()))) return false;
        requests.clear();
        parallel_villages(villages.size(),[&](size_t i) {
            auto &v=villages[i];
            if((v.matches&wanted) || v.cursor==v.placed.size()) return;
            if(depth==0) v.center(heights[i]);
            v.advance(depth,heights.data()+offsets[i],wanted);
        });
    }
    result.clear();
    for(const auto &v:villages) {
        result.push_back(v.matches);
#ifdef HELIX_LAYOUT_TEST
        std::cout<<"LAYOUT "<<int64_t(v.start.seed)<<" "<<v.start.x/16<<" "<<v.start.z/16<<" "<<v.start.style;
        for(const auto &p:v.placed) {
            auto b=p.box;
            std::cout<<" "<<names[p.id]<<","<<p.rotation<<","<<b.x0<<","<<b.y0<<","<<b.z0
                     <<","<<b.x1<<","<<b.y1<<","<<b.z1;
        }
        std::cout<<'\n';
#endif
    }
    if(completed) *completed=std::move(villages);
    return true;
}
} // namespace layout264
