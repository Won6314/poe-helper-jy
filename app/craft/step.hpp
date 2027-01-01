#pragma once
#include <algorithm>
#include <array>
#include <cassert>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <deque>
#include <fstream>
#include <map>
#include <numeric>
#include <memory>
#include <omp.h>
#include <sstream>
#include <stdexcept>
#include <unordered_map>
#include <vector>
using namespace std;

using Key = __uint128_t;
struct Hash {
    size_t operator()(Key x) const {
        uint64_t v=uint64_t(x) ^ (uint64_t(x>>64)*0x9e3779b97f4a7c15ULL);
        v=(v^(v>>30))*0xbf58476d1ce4e5b9ULL;
        return v^(v>>27);
    }
};
template<class T> using Index=unordered_map<Key,T,Hash>;
Key readKey(istream& in) {
    string text;in>>text;Key k=0;
    for(char c:text) k=k*10+c-'0';
    return k;
}
string digits(Key k) {
    if(k<=UINT64_MAX) return to_string(uint64_t(k));
    return digits(k/10)+char('0'+k%10);
}
enum Mark {Locked=1, Offered=2, Made=4};
int first(Key k) {return k&65535;}
int mark(int x) {return x&7;}
int row(int x) {return x>>3;}
Key add(Key k,int x) {
    if(!k||x<=first(k)) return (k<<16)|x;
    return (add(k>>16,x)<<16)|first(k);
}
Key drop(Key k,int x) {
    assert(k);
    if(x==first(k)) return k>>16;
    return (drop(k>>16,x)<<16)|first(k);
}
Key locks(Key k) {
    Key result=0;
    for(;k;k>>=16) if(first(k)&Locked) result=add(result,first(k));
    return result;
}
int sizeOf(Key k) {int n=0;for(;k;k>>=16)n++;return n;}
enum Rarity {Normal,Magic,Rare};                     // a rare item has no marker; the others have one, a line on side 2 whose group is the rarity
struct Line {
    int side,group,n,marks;
    int same,held;                                   // same: the row of the table that this row is a case of, or 0. held: it is on an item and never added
    vector<double> weight;
    vector<vector<double>> members;
    vector<double> level,above;                      // the chance of each required level, and of a higher one
    bool admits(int x) const {return marks>>mark(x)&1;}
};
struct Shape {
    int count[2]={}, flags[3]={}, mask=0,total=0,rarity=Rare;
    unsigned char used[256]={};
    void insert(int x,const Line& l) {
        if(l.side==2){rarity=l.group;return;}
        count[l.side]++;used[l.group]++;mask|=mark(x);total++;
        for(int j=0;j<3;j++) flags[j]+=x>>j&1;
    }
};
struct Change {int from,to;double w;};
enum Kind {Erase,Add,ChangeLine,MarkLine,SetRarity};
struct Step {
    int kind,side,n,flag,exclude,only,minimum,choose,full,destination;      // Erase: n<0 is every line. SetRarity: to n, from any in the bits of minimum
    int pool,count,extra,more,sidePool;
    int lowest,rerolls;                              // removes the lowest required level; the offers may be drawn again
    vector<Change> changes;
    bool allows(int s) const {return side<0||side==s;}
    bool choice() const {return count>1||more||rerolls;}
};
struct Action {
    double cost;
    int minimum,forbid,needs,opened,guess,rarities,gain=0;      // guess: a chance here has no source. rarities: a bit for each
    vector<int> blocked;
    vector<Step> steps;
    bool permitsLevel(int n) const {return !n || !(forbid&Locked);}
    bool legal(const Shape& a,int capacity) const {
        if(!(rarities>>a.rarity&1)||a.total<minimum||(a.mask&forbid)||(a.mask&needs)!=needs||(opened&&a.total==capacity))return false;
        for(int g:blocked) if(a.used[g]) return false;
        return true;
    }
};
struct Mean {
    double v=0,p=0,c=0,high=0;
    Key example=0,cut=0;
    void include(double w,const Mean& r) {
        v+=w*r.v;p+=w*r.p;c+=w*r.c;
        if(w>0&&r.high>high){high=r.high;example=r.example;cut=r.cut;}
    }
};
struct Answer {
    double v=0,p=0,c=0;
    int action=-1;
    Key example=0,cut=0;
    Mean result(Key k) const {return Mean{v,p,c,v,k};}
    void accept(const Mean& m,double cost,int id) {
        if(m.v-cost>v){v=m.v-cost;p=m.p;c=m.c+cost;example=m.example;action=id;cut=m.cut;}
    }
};
struct Transition {
    Key low;
    double weight;
    Key cut=0;
    int offer=0;
};
int combinations(int n,int k) {
    int x=1;
    for(int i=1;i<=k;i++)x=x*(n+1-i)/i;
    return x;
}
struct Rules {
    int cap[3][2],limit[4],goals,pools,levels,capacity;
    int marker[3]={};
    double floor=0;                                  // an item worth no more than this counts as worthless
    double least=1e-11;                              // a smaller gain is no gain
    vector<int> strict;                              // goals that may not use a guessed chance
    vector<Line> lines;
    vector<Action> actions;
    vector<int> restore;
    bool exact=false;                                // are there rows with an exact level

    // The item with its exact levels forgotten: of every line, or only of the fractured ones.
    Key common(Key k,bool every=true) const {
        if(!exact)return k;
        Key out=0;
        for(;k;k>>=16) {
            int x=first(k),same=lines[row(x)].same;
            out=add(out,same&&(every||x&Locked)?8*same|mark(x):x);
        }
        return out;
    }
    // Levels matter no more once a line is fractured, and are followed no longer once all the held lines are gone.
    Key settled(Key k) const {
        if(!exact)return k;
        bool held=false;
        for(Key z=k;z;z>>=16)held|=lines[row(first(z))].held&&!(first(z)&Locked);
        return common(k,!held);
    }
    // The lines of k that are not in what was kept of it. That may have been settled; a held line is then among the missing.
    Key missing(Key k,Key kept) const {
        for(;kept;kept>>=16) {
            int x=first(kept),y=0;
            for(Key z=k;z;z>>=16) {
                int c=first(z);
                if(c==x){y=c;break;}
                if(first(common(c))==x&&!(y&&lines[row(c)].held))y=c;
            }
            k=drop(k,y);
        }
        return k;
    }
    bool may(int g,int id) const {return !strict[g]||!actions[id].guess;}
    Shape shape(Key k) const {
        Shape a;
        for(;k;k>>=16) {int x=first(k);a.insert(x,lines[row(x)]);}
        return a;
    }
    bool room(const Shape& a,int s) const {return s<2&&a.count[s]<cap[a.rarity][s];}
    int full(const Shape& a) const {return cap[a.rarity][0]+cap[a.rarity][1];}
    bool legal(const Action& a,const Shape& s) const {return a.legal(s,full(s));}
    // The item without its marker, made another rarity. 0 may also be the empty rare item, so the caller checks the counts.
    Key turned(Key k,const Shape& a,int to) const {
        if(marker[a.rarity])k=drop(k,marker[a.rarity]);
        return marker[to]?add(k,marker[to]):k;
    }
    // The chance that a line x of p is the one with the lowest required level. Equal levels are taken at random,
    // fractured lines are passed over.
    double lowest(Key p,int x) const {
        const Line *own=nullptr,*others[8];
        int n=0,copies=0;
        for(;p;p>>=16) {
            int y=first(p);auto& l=lines[row(y)];
            if(l.side==2||(y&Locked))continue;
            copies+=y==x;
            if(y==x&&!own)own=&l;else others[n++]=&l;
        }
        double sum=0;
        for(int b=0;b<levels;b++)if(own->level[b]>0)
            for(auto [u,w]:{pair{.1127016653792583,5/18.},{.5,8/18.},{.8872983346207417,5/18.}}) {      // exact for up to six lines
                double all=w;
                for(int j=0;j<n;j++)all*=others[j]->above[b]+others[j]->level[b]*(1-u);
                sum+=own->level[b]*all;
            }
        return copies*sum;
    }
    bool fits(const Shape& a,int x) const {
        auto& l=lines[row(x)];
        if(!room(a,l.side)||a.used[l.group]>=l.n||!l.admits(x))return false;
        for(int j=0;j<3;j++) if((x>>j&1)&&a.flags[j]>=limit[j+1])return false;
        return true;
    }
    double weight(const Shape& a,int i,int pool) const {
        auto& l=lines[i];
        return (l.n-a.used[l.group])*l.weight[pool];
    }
    double sum(const Shape& a,int pool,int side) const {
        double total=0;
        for(int i=1;i<int(lines.size());i++) {
            auto& l=lines[i];
            if((side<0||side==l.side)&&room(a,l.side))total+=weight(a,i,pool);
        }
        return total;
    }
    bool eligible(const Step& t,int x,const Shape& a) const {
        int s=lines[row(x)].side;
        return s<2&&!(x&(Locked|t.exclude))&&(!t.only||(x&t.only))&&t.allows(s)
            && (t.destination<0||room(a,t.destination)||t.destination==s);
    }
    template<class F> void restoreLines(Key m,Key k,int start,int n,const Step& t,const Shape& a,F& emit,Key erased=0) const {
        if(!n) {
            if(t.full&&a.total!=full(a))return;
            if(t.choose&&t.destination<0){emit(Transition{k,1,erased});return;}
            Key cut=0;
            int count=0,ways=1;
            for(Key xs=k,keep=m;xs;) {
                int x=first(xs),copies=0,removed=0;
                while(first(xs)==x) {
                    if(first(keep)==x)keep>>=16;
                    else {removed++;cut=add(cut,x);}
                    copies++;xs>>=16;
                }
                if(!eligible(t,x,a)) {if(removed)return;continue;}
                count+=copies;
                ways*=combinations(copies,removed);
            }
            emit(Transition{k,t.choose?1.:double(ways)/combinations(count,t.n),t.choose?cut:0});
            return;
        }
        for(int j=start;j<int(restore.size());j++){
            int x=restore[j];
            if(!fits(a,x)||!eligible(t,x,a))continue;
            Key next=add(k,x),cut=t.choose?add(erased,x):0;
            if(n==1&&t.choose&&t.destination<0){emit(Transition{next,1,cut});continue;}
            Shape b=a;b.insert(x,lines[row(x)]);
            restoreLines(m,next,j,n-1,t,b,emit,cut);
        }
    }
    // Every item of this rarity without fractured lines.
    template<class F> void everything(Key k,int start,const Shape& a,F& emit) const {
        emit(Transition{k,1});
        for(int j=start;j<int(restore.size());j++)if(int x=restore[j];fits(a,x)) {
            Shape b=a;b.insert(x,lines[row(x)]);
            everything(add(k,x),j,b,emit);
        }
    }
    double changeMass(Key k,const Step& t) const {
        double mass=0;
        for(Key xs=k;xs;xs>>=16) {
            int x=first(xs);
            if(x&Locked||!t.allows(lines[row(x)].side))continue;
            for(auto& c:t.changes) if(c.from==(x&~7)&&fits(shape(drop(k,x)),c.to|mark(x)))mass+=c.w;
        }
        return mass;
    }
    // Each inverse edge carries its forward probability, including the mass of
    // unsuccessful outcomes. No forward simulation of a proposed predecessor.
    template<class F> void before(const Step& t,Key k,F emit) const {
        if(t.kind==Erase) {
            auto a=shape(k);
            if(t.n<0) {
                if(!a.total)everything(k,0,a,emit);
                return;
            }
            if(t.lowest) {
                for(int x:restore)if(fits(a,x)&&eligible(t,x,a)) {
                    Key p=add(k,x);
                    if(double w=lowest(p,x);w>1e-12)emit(Transition{p,w});
                }
                return;
            }
            if(t.full&&a.total<full(a))emit(Transition{k,1});
            if(a.total+t.n<=full(a)&&(!t.full||a.total+t.n==full(a)))
                restoreLines(k,k,0,t.n,t,a,emit);
            return;
        }
        if(t.kind==SetRarity) {
            auto a=shape(k);
            if(a.rarity==t.n)for(int from=0;from<3;from++)
                if(from!=t.n&&(t.minimum>>from&1)&&a.count[0]<=cap[from][0]&&a.count[1]<=cap[from][1])emit(Transition{turned(k,a,from),1});
            return;
        }
        int prev=0;
        for(Key xs=k;xs;xs>>=16) {
            int x=first(xs),i=row(x),s=lines[i].side;
            if(prev==x||!t.allows(s))continue;
            prev=x;
            if(t.kind==Add) {
                if(mark(x)!=t.flag)continue;
                if(!lines[i].weight[t.pool]&&(!t.more||!lines[i].weight[t.extra]))continue;
                Key m=drop(k,x);auto a=shape(m);
                if(!fits(a,x))continue;
                if(t.choice()||t.sidePool>=0) {
                    double side=1;
                    if(t.sidePool>=0){
                        double w=sum(a,t.sidePool,s);
                        if(w<=0)continue;
                        if(t.side<0)side=w/(w+sum(a,t.sidePool,1-s));
                    }
                    if(t.choice())emit(Transition{m,side,0,x});
                    else emit(Transition{m,side*weight(a,i,t.pool)/sum(a,t.pool,s)});
                } else emit(Transition{m,weight(a,i,t.pool)/sum(a,t.pool,t.side)});
            } else if(t.kind==MarkLine) {
                if((x&t.flag)!=t.flag)continue;
                int y=x^t.flag;
                Key m=drop(k,x);
                if(!fits(shape(m),y))continue;
                Key p=add(m,y);auto a=shape(p);
                int n=0,ways=0;
                for(Key z=p;z;z>>=16) {
                    int q=first(z);
                    if(eligible(t,q,a)&&!(q&t.flag)&&fits(shape(drop(p,q)),q|t.flag)){
                        n++;ways+=q==y;
                    }
                }
                if(ways&&n>=t.minimum)emit(Transition{p,double(ways)/n});
            } else if(t.kind==ChangeLine&&!(x&Locked)) {
                Key m=drop(k,x);auto a=shape(m);
                for(auto& c:t.changes) if(c.to==(x&~7)&&c.w>0&&fits(a,c.from|mark(x))) {
                    int y=c.from|mark(x);
                    Key p=add(m,y);
                    int ways=0;
                    for(Key z=p;z;z>>=16)ways+=first(z)==y;
                    double mass=changeMass(p,t);
                    if(mass>0)emit(Transition{p,c.w*ways/mass});
                }
            }
        }
    }
    explicit Rules(istream& in) {
        int nl,na;
        for(auto& c:cap)in>>c[0]>>c[1];
        in>>goals;
        strict.resize(max(goals,0));
        for(auto& s:strict)in>>s;
        in>>pools>>levels>>nl>>na;
        capacity=cap[Rare][0]+cap[Rare][1];
        for(auto& i:limit)in>>i;
        if(nl>8191||capacity>8||goals<1)throw runtime_error("table capacity");
        lines.resize(nl+1);
        for(int i=1;i<=nl;i++){
            auto& l=lines[i];int has;
            in>>l.side>>l.group>>l.n>>l.marks>>l.same>>l.held>>has;
            exact|=l.same>0;
            if(l.group<0||l.group>=256)throw runtime_error("group");
            if(l.side==2)marker[l.group]=8*i;
            else for(int j=0;j<8;j++)if(l.admits(j)&&!(j&Locked))restore.push_back(8*i+j);
            l.weight.resize(pools);
            for(auto& w:l.weight)in>>w;
            l.level.resize(levels);l.above.resize(levels);
            for(auto& w:l.level)in>>w;
            for(int b=levels-1;b>0;b--)l.above[b-1]=l.above[b]+l.level[b];
            if(has){
                l.members.resize(l.n,vector<double>(pools));
                for(auto& a:l.members)for(auto& w:a)in>>w;
            }
        }
        actions.resize(na);
        for(auto& a:actions){
            int n;
            in>>a.cost>>a.minimum>>a.forbid>>a.needs>>a.opened>>a.guess>>a.rarities>>n;
            a.blocked.resize(n);
            for(int& x:a.blocked)in>>x;
            in>>n;a.steps.resize(n);
            for(auto& t:a.steps) {
                in>>t.kind>>t.side>>t.n>>t.flag>>t.exclude>>t.only>>t.minimum
                  >>t.choose>>t.full>>t.destination>>t.pool>>t.count>>t.extra>>t.more>>t.sidePool>>t.lowest>>t.rerolls>>n;
                t.changes.resize(n);
                for(auto& c:t.changes)in>>c.from>>c.to>>c.w;
                if(t.kind<0||t.kind>SetRarity||t.count<=0||t.more<0)throw runtime_error("unsupported operation or invalid offer count");
                if(t.flag&Locked)a.gain++;
            }
        }
    }
};
struct Pool {
    vector<double> w,u;
    double total=0,accepted=0,sum=0,adjust=0;
    int draws=0;
    void clear(int count) {
        draws=min(count,int(w.size()));
        u.assign(w.size(),0);accepted=sum=adjust=0;
    }
    double cumulative(int left,double available) {
        if(!left)return 1;
        double sum=0;
        for(int i=0;i<int(w.size());i++)if(u[i]>0){
            double acceptedMass=u[i];u[i]=0;
            sum+=acceptedMass*cumulative(left-1,available-w[i]);
            u[i]=acceptedMass;
        }
        return sum/available;
    }
    // Incremental CDF of the best offer, without replacement of original groups.
    double include(int i,double m) {
        double a=u[i],b=a+m;
        if(draws==2) {
            sum+=m/(total-w[i]);adjust+=m*(a+b)/(total-w[i]);
        } else if(draws==3) {
            const double left=total-w[i],each=1/left;
            const double *us=u.data(),*ws=w.data();
            double more=0,also=0;
            u[i]=0;                                  // the same group is not drawn twice
            #pragma omp simd reduction(+:more,also)
            for(int j=0;j<int(u.size());j++) {
                double rest=left-ws[j],z=us[j]>0?m*us[j]*(each+1/(total-ws[j]))/rest:0;
                more+=z;also+=z*(a+b+us[j]);
            }
            sum+=more;adjust+=also;
        }
        u[i]=b; accepted+=m;
        if(draws>3)return clamp(cumulative(draws,total),0.,1.);
        return clamp((draws==1?accepted:accepted*sum-adjust)/total,0.,1.);
    }
};

// Storage. Items are numbered and refer to each other by number, not address.
// Rows of equal width in fixed blocks: growing never copies what is stored.
template<class T> struct Blocks {
    static constexpr size_t B=4096;
    size_t width,n=0;
    vector<unique_ptr<T[]>> blocks;
    explicit Blocks(size_t w=1):width(w){}
    T* row(size_t i) const {return &blocks[i/B][i%B*width];}
    T& operator[](size_t i) const {return *row(i);}
    uint32_t add() {
        if(n>=1u<<30)throw runtime_error("too many items");
        if(n==blocks.size()*B)blocks.push_back(make_unique<T[]>(B*width));
        return n++;
    }
};
// Open addressing. A slot holds number+1; the keys stay with the items.
struct Slots {
    vector<uint32_t> at=vector<uint32_t>(16);
    size_t used=0;
    template<class Code,class Same> uint32_t& seek(size_t h,Code code,Same same) {
        if(used*4>=at.size()*3) {
            vector<uint32_t> old(at.size()*2);
            old.swap(at);
            for(auto x:old)if(x)*probe(code(x-1),[](uint32_t){return false;})=x;
        }
        return *probe(h,same);
    }
    template<class Same> uint32_t* probe(size_t h,Same same) {
        size_t mask=at.size()-1,i=h&mask;
        while(at[i]&&!same(at[i]-1))i=(i+1)&mask;
        return &at[i];
    }
};
struct Keys {
    Slots slots;
    vector<Key> keys;
    pair<uint32_t,bool> put(Key k) {
        auto& s=slots.seek(Hash()(k),[&](uint32_t i){return Hash()(keys[i]);},[&](uint32_t i){return keys[i]==k;});
        if(s)return {s-1,false};
        keys.push_back(k);slots.used++;s=keys.size();
        return {s-1,true};
    }
};
// Items of one lock set. Answers exist only for items worth something.
struct Nodes {
    size_t goals;
    Keys keys;
    vector<uint32_t> at;
    vector<Answer> answers;
    explicit Nodes(int g):goals(g){}
    size_t size() const {return at.size();}
    Key key(uint32_t i) const {return keys.keys[i];}
    uint32_t put(Key k) {
        auto [i,fresh]=keys.put(k);
        if(fresh)at.push_back(0);
        return i;
    }
    bool positive(uint32_t i) const {return at[i];}
    Answer* scores(uint32_t i) {return at[i]?&answers[(at[i]-1)*goals]:nullptr;}
    Answer* open(uint32_t i) {
        if(!at[i]){answers.resize(answers.size()+goals);at[i]=answers.size()/goals;}
        return scores(i);
    }
    // The finished table: worthless items are the default and need no row.
    void keep() {
        Nodes only(goals);
        only.answers.reserve(answers.size());
        only.keys.keys.reserve(answers.size()/goals);
        for(uint32_t i=0;i<size();i++)if(positive(i))copy_n(scores(i),goals,only.open(only.put(key(i))));
        *this=move(only);
    }
};

struct Offer {
    double weight,score;
    int group,code;
    uint32_t input;
};
struct Choice {
    Pool pools[2];
    vector<Offer> offers;
    int count,more,rerolls;
    struct Ranking {vector<int> order; vector<double> probability,again;};
    vector<Ranking> ranking;
    // How often each offer is what one takes.
    const vector<double>& chance(int g) const {return rerolls?ranking[g].again:ranking[g].probability;}
    // Draws again when the best offer is worth less than a new draw on average. The first offers are gone then.
    void drawAgain(int g) {
        auto& rank=ranking[g];
        rank.again=rank.probability;
        for(int i=0;i<rerolls;i++){
            double fresh=0,below=0;
            for(size_t j=0;j<offers.size();j++)fresh+=rank.again[j]*offers[j].score;
            for(size_t j=0;j<offers.size();j++)if(offers[j].score<fresh)below+=rank.probability[j];
            for(size_t j=0;j<offers.size();j++)rank.again[j]=below*rank.again[j]+(offers[j].score<fresh?0:rank.probability[j]);
        }
    }
    Choice(const Rules& r,const Step& d,Key k,int side):count(d.count),more(d.more),rerolls(d.rerolls){
        ranking.resize(r.goals);
        auto a=r.shape(k);
        int offsets[2][256]={};                      // a group may have lines in both pools
        for(int i=1;i<int(r.lines.size());i++){
            auto& l=r.lines[i];
            int n=l.n-a.used[l.group];
            if((side>=0&&side!=l.side)||!r.room(a,l.side)||!n)continue;
            int which=d.more&&l.weight[d.extra]>0;
            int col=which?d.extra:d.pool;
            if(!l.weight[col])continue;
            auto& p=pools[which];
            auto& at=offsets[which][l.group];
            if(!at){
                at=1+p.w.size();p.w.resize(p.w.size()+n);
            }
            for(int j=0;j<n;j++){
                double w=!l.members.empty()&&n==l.n?l.members[j][col]:l.weight[col];
                if(!w)continue;
                int g=at-1+j;
                p.w[g]+=w;p.total+=w;
                offers.push_back({w,0,which?~g:g,8*i+d.flag,0});
            }
        }
        for(auto& p:pools){
            for(auto& o:offers)if((&p==pools)==(o.group>=0)){
                int i=o.group>=0?o.group:~o.group;
                int j=i-std::count(p.w.begin(),p.w.begin()+i,0.);
                o.group=o.group>=0?j:~j;
            }
            erase(p.w,0.);
        }
    }
    void bind(int code,uint32_t input){
        for(auto& o:offers)if(o.code==code)o.input=input;
    }
    // value(input) is the outcome behind an offer; input 0 is worth nothing.
    template<class T,class Value> T calculate(int g,Value value) {
        for(auto& o:offers)o.score=value(o.input).v;
        auto& rank=ranking[g];
        auto lower=[&](int i,int j){
            auto& x=offers[i];auto& y=offers[j];
            if(x.score!=y.score)return x.score<y.score;
            return x.group<y.group;
        };
        if(rank.order.empty()||!is_sorted(rank.order.begin(),rank.order.end(),lower)){
            if(rank.order.empty()){
                for(int i=0;i<int(offers.size());i++)rank.order.push_back(i);
                rank.probability.resize(offers.size());
            }
            sort(rank.order.begin(),rank.order.end(),lower);
            pools[0].clear(count+(pools[1].total?0:more));pools[1].clear(more);
            double cdf[2]={pools[0].total?0.:1.,pools[1].total?0.:1.},prev=0;
            for(int i:rank.order){
                auto& e=offers[i];int j=e.group<0;
                cdf[j]=pools[j].include(j?~e.group:e.group,e.weight);
                double next=max(prev,cdf[0]*cdf[1]);
                rank.probability[i]=next-prev;prev=next;
            }
            assert(abs(prev-1)<1e-8);
        }
        if(rerolls)drawAgain(g);
        auto& taken=chance(g);
        T result;
        for(int i:rank.order)if(offers[i].score>0&&taken[i]>0)
            result.include(taken[i],value(offers[i].input));
        return result;
    }
};
struct Score {
    double v=0,p=0,c=0;
    void include(double w,const Score& r) {v+=w*r.v;p+=w*r.p;c+=w*r.c;}
};
// Where a value came from: shown to the user, so read once from the final graph.
struct Trail {double high=0;Key example=0,cut=0;};

// The suffix of a recipe is one expression per reachable intermediate item.
// Only positive outputs need links. Denominators and offer pools include all rolls.
// A source is 0 (worthless), 2n+2 for node n or 2e+3 for expression e.
// Lists run through next fields (number+1, 0 ends) in the order of linking.
struct Module {
    struct Term {double w;uint32_t source,next;};
    struct Parent {uint32_t expr,next;};
    struct Link {uint32_t parents=0,lastParent=0,options=0,lastOption=0;bool pending=false,expanded=false,active=false;};
    struct Expression {
        Key key;
        uint32_t terms=0,lastTerm=0,parents=0,lastParent=0;
        uint32_t owner=0,nextOption=0,place=0;       // owner: choice+1 of an offer, else node+1 of a first step
        bool dirty=true,choose=false,offer=false;
    };
    const Rules& r;
    Nodes& nodes;
    Blocks<Link> links;
    Blocks<Expression> exprs;
    Blocks<Score> cache;
    Blocks<Term> terms;
    Blocks<Parent> parents;
    deque<Choice> choices;
    Slots slots;
    vector<uint32_t> base;                           // first place of each action: 4 per step (suffix, offers by side)
    vector<int> action;                              // place -> action
    vector<uint32_t> offers;                         // place of an offer -> of the first action whose last step shows the same ones
    vector<uint32_t> queue;
    vector<int> stage;                               // place -> when to calculate: what an expression reads has a higher one
    vector<vector<uint32_t>> stale;                  // dirty expressions by stage, kept only when they are calculated together

    Module(const Rules& rules,Nodes& n,bool together=false):r(rules),nodes(n),cache(rules.goals){
        for(int id=0;id<int(r.actions.size());id++){
            base.push_back(action.size());
            action.resize(action.size()+4*r.actions[id].steps.size(),id);
            for(int i=0;i<4*int(r.actions[id].steps.size());i++)stage.push_back(i/4*2+(i%4>0));
        }
        offers.resize(action.size());
        iota(offers.begin(),offers.end(),0);
        map<vector<int>,uint32_t> known;
        for(int id=0;id<int(r.actions.size());id++){
            auto& a=r.actions[id];int last=int(a.steps.size())-1;auto& t=a.steps[last];
            if(t.kind==Add&&t.choice()&&!a.gain)for(int s=t.sidePool>=0?0:t.side;s<(t.sidePool>=0?2:t.side+1);s++)if(t.sidePool<0||t.allows(s)){
                uint32_t own=base[id]+4*last+s+2;
                offers[own]=known.try_emplace({last,s,t.pool,t.count,t.extra,t.more,t.flag,t.rerolls,a.guess},own).first->second;
            }
        }
        while(links.n<nodes.size())links.add();
        if(together)stale.resize(1+*max_element(stage.begin(),stage.end()));
    }
    uint32_t put(Key k){
        auto n=nodes.put(k);
        if(n==links.n)links.add();
        return n;
    }
    void schedule(uint32_t n){if(!links[n].pending){queue.push_back(n);links[n].pending=true;}}
    void invalidate(uint32_t i){
        auto& e=exprs[i];
        if(e.dirty)return;
        e.dirty=true;
        if(!stale.empty())stale[stage[e.place]].push_back(i);
        if(e.owner&&!e.offer)schedule(e.owner-1);
        invalidateList(e.parents);
    }
    void invalidateList(uint32_t p){for(;p;p=parents[p-1].next)invalidate(parents[p-1].expr);}
    template<class T> static void chain(Blocks<T>& all,uint32_t& head,uint32_t& last,uint32_t item){
        (head?all[last-1].next:head)=item+1;last=item+1;
    }
    void link(uint32_t source,uint32_t e){
        auto p=parents.add();
        parents[p].expr=e;
        uint32_t i=source/2-1;
        if(source&1)chain(parents,exprs[i].parents,exprs[i].lastParent,p);
        else chain(parents,links[i].parents,links[i].lastParent,p);
        invalidate(e);
    }
    pair<uint32_t,bool> expression(Key k,uint32_t place){
        auto code=[](Key k,uint32_t place){return Hash()(k)+place*0x9e3779b97f4a7c15ULL;};
        auto& s=slots.seek(code(k,place),[&](uint32_t i){return code(exprs[i].key,exprs[i].place);},
            [&](uint32_t i){return exprs[i].key==k&&exprs[i].place==place;});
        if(s)return {s-1,false};
        auto i=exprs.add();cache.add();
        exprs[i].key=k;exprs[i].place=place;
        slots.used++;s=i+1;
        if(!stale.empty())stale[stage[place]].push_back(i);
        return {i,true};
    }
    void connect(int id,int index,Key k,uint32_t output){
        auto& a=r.actions[id];auto& t=a.steps[index];
        r.before(t,k,[&](Transition edge){
            Key p=edge.low;
            if(!index&&!r.legal(a,r.shape(p)))return;
            uint32_t source=output,place=base[id]+4*index;
            if(edge.offer){
                int s=t.sidePool>=0?r.lines[row(edge.offer)].side:t.side;
                uint32_t own=place+s+2,shared=offers[own];
                auto [x,fresh]=expression(p,shared);
                if(fresh){
                    choices.emplace_back(r,t,p,s);
                    exprs[x].offer=true;exprs[x].owner=choices.size();
                }
                if(own==shared){choices[exprs[x].owner-1].bind(edge.offer,source);link(source,x);}
                source=2*x+3;
            }
            auto [i,fresh]=expression(p,place);
            auto& e=exprs[i];
            if(edge.offer)for(auto n=e.terms;n;n=terms[n-1].next)if(terms[n-1].source==source)return;
            auto n=terms.add();
            terms[n].w=edge.weight;terms[n].source=source;
            chain(terms,e.terms,e.lastTerm,n);
            link(source,i);
            if(!fresh)return;
            e.choose=t.choose;
            if(index)connect(id,index-1,p,2*i+3);
            else {
                auto n=put(p);
                e.owner=n+1;
                auto& l=links[n];
                (l.options?exprs[l.lastOption-1].nextOption:l.options)=i+1;l.lastOption=i+1;
                schedule(n);
            }
        });
    }
    void upstream(uint32_t n,bool create){
        invalidateList(links[n].parents);
        if(create)for(int i=0;i<int(r.actions.size());i++){
            auto& a=r.actions[i];
            if(!a.gain)connect(i,int(a.steps.size())-1,nodes.key(n),2*n+2);
        }
    }
    Score value(uint32_t source,int g){
        if(!source)return {};
        uint32_t i=source/2-1;
        if(source&1){calculate(i);return cache.row(i)[g];}
        auto s=nodes.scores(i);
        return s?Score{s[g].v,s[g].p,s[g].c}:Score{};
    }
    void calculate(uint32_t i){
        auto& e=exprs[i];
        if(!e.dirty)return;
        e.dirty=false;
        for(int g=0;g<r.goals;g++){
            Score m;
            if(!r.may(g,action[e.place])){cache.row(i)[g]=m;continue;}
            if(e.offer)m=choices[e.owner-1].calculate<Score>(g,[&](uint32_t s){return value(s,g);});
            else for(auto t=e.terms;t;t=terms[t-1].next){
                auto v=value(terms[t-1].source,g);
                if(!e.choose)m.include(terms[t-1].w,v);
                else if(v.v>m.v)m=v;
            }
            cache.row(i)[g]=m;
        }
    }
    // Everything dirty, by several workers. Each writes only its own expressions.
    void refresh(){
        for(int k=int(stale.size())-1;k>=0;k--){
            auto& xs=stale[k];
            #pragma omp parallel for schedule(dynamic,64) if(xs.size()>1000)
            for(size_t i=0;i<xs.size();i++)calculate(xs[i]);
            xs.clear();
        }
    }
    void evaluate(uint32_t n,Answer* best){
        for(auto o=links[n].options;o;o=exprs[o-1].nextOption){
            calculate(o-1);
            int id=action[exprs[o-1].place];
            double cost=r.actions[id].cost;
            for(int g=0;g<r.goals;g++){
                auto& m=cache.row(o-1)[g];
                if(r.may(g,id)&&m.v-cost>best[g].v)best[g]={m.v-cost,m.p,m.c+cost,id};
            }
        }
    }
    // The first term that reaches the maximum of a free choice.
    uint32_t chosen(uint32_t i,int g){
        double best=cache.row(i)[g].v;
        for(auto t=exprs[i].terms;t&&best>0;t=terms[t-1].next)
            if(value(terms[t-1].source,g).v==best)return terms[t-1].source;
        return 0;
    }
    // Calls visit(source,weight) for what an expression is averaged from.
    template<class Visit> void each(uint32_t i,int g,Visit visit){
        auto& e=exprs[i];
        if(e.offer){
            auto& c=choices[e.owner-1];auto& taken=c.chance(g);
            for(int o:c.ranking[g].order)if(c.offers[o].input&&taken[o]>0)visit(c.offers[o].input,taken[o]);
        } else if(e.choose){
            if(auto s=chosen(i,g))visit(s,1.);
        } else for(auto t=e.terms;t;t=terms[t-1].next)visit(terms[t-1].source,terms[t-1].w);
    }
    Key keyOf(uint32_t source){return source&1?exprs[source/2-1].key:nodes.key(source/2-1);}
    Trail trace(uint32_t source,int g,unordered_map<uint32_t,Trail>* met=nullptr){
        if(met)if(auto it=met->find(source);it!=met->end())return it->second;
        uint32_t i=source/2-1;
        if(!(source&1)){
            auto s=nodes.scores(i);
            return s&&s[g].v>0?Trail{s[g].v,nodes.key(i)}:Trail{};
        }
        calculate(i);
        Trail best;
        each(i,g,[&](uint32_t s,double){
            auto t=trace(s,g,met);
            if(t.high<=best.high)return;
            best=t;
            if(exprs[i].choose){
                best.cut=r.missing(exprs[i].key,keyOf(s));    // was removed
            }
        });
        if(met)(*met)[source]=best;
        return best;
    }
    // Freeze the selected policy into sparse linear rows. Iterating a fixed
    // policy only raises lower bounds; the next sweep compares every recipe.
    struct Linear {
        struct Edge {Answer* dest;double w;};
        struct Row {Answer* score;double cost;size_t end;};
        vector<Row> rows;
        vector<Edge> edges;
        // One pass in place. An action that can leave the item as it was is repeated until it does not.
        double improve(bool fixed){
            double raised=0;                         // the largest change
            size_t i=0;
            for(auto& row:rows){
                double v=-row.cost,p=0,c=row.cost,out=1;
                for(;i<row.end;i++){
                    auto [dest,w]=edges[i];
                    if(dest==row.score){out-=w;continue;}
                    v+=w*dest->v;p+=w*dest->p;c+=w*dest->c;
                }
                if(out<1e-12)continue;
                v/=out;p/=out;c/=out;
                auto& x=*row.score;
                if(fixed){
                    raised=max({raised,abs(x.p-p),abs(x.c-c)});
                    x.p=p;x.c=c;
                } else if(v>x.v){raised=max(raised,v-x.v);x.v=v;x.p=p;x.c=c;}
            }
            return raised;
        }
    };
    void append(Linear& policy,uint32_t source,int g,double w){
        uint32_t i=source/2-1;
        if(source&1){
            calculate(i);
            each(i,g,[&](uint32_t s,double x){append(policy,s,g,w*x);});
        } else if(auto s=nodes.scores(i);s&&s[g].v>0)policy.edges.push_back({&s[g],w});
    }
    void freeze(uint32_t n,Linear& policy,bool final){
        auto s=nodes.scores(n);
        for(int g=0;s&&g<r.goals;g++){
            auto& x=s[g];
            if(x.action<0)continue;
            for(auto o=links[n].options;o;o=exprs[o-1].nextOption)if(action[exprs[o-1].place]==x.action){
                if(final){auto t=trace(2*(o-1)+3,g);x.example=t.example;x.cut=t.cut;}
                append(policy,2*(o-1)+3,g,1.);
                policy.rows.push_back({&x,r.actions[x.action].cost,policy.edges.size()});
                break;
            }
        }
    }
};

// Between levels the upper values are final. Reduce each suffix once and
// discard it before expanding the next, even for long sequences of draws.
template<class Emit> void transfer(const Rules& r,int id,const vector<Nodes*>& upper,Emit emit) {
    struct Batch {
        Keys keys;
        Blocks<Mean> means;
        explicit Batch(int g):means(g){}
        Mean* put(Key k){auto [i,fresh]=keys.put(k);if(fresh)means.add();return means.row(i);}
    };
    auto& a=r.actions[id];
    Batch values(r.goals);
    for(int i=int(a.steps.size())-1;i>=0;i--){
        auto& step=a.steps[i];
        Batch next(r.goals);
        struct Selection {unique_ptr<Choice> choice;double w;};
        array<Index<Selection>,3> selections;
        Blocks<Mean> constants(r.goals);
        auto fold=[&](Key k,const Mean* v){
            bool test=!i;
            if(test&&a.rarities==1<<Rare&&step.kind==Erase&&step.n>0&&step.destination<0&&step.choose&&!step.full&&a.blocked.empty()&&!a.needs&&!a.opened&&!(a.forbid&~Locked)){
                if(r.shape(k).rarity!=Rare||sizeOf(k)+step.n<a.minimum||(locks(k)&&a.forbid&Locked))return;
                test=false;
            }
            r.before(step,k,[&](Transition e){
                if(test&&!r.legal(a,r.shape(e.low)))return;
                if(e.offer){
                    int s=step.sidePool>=0?r.lines[row(e.offer)].side:step.side;
                    auto& x=selections[s+1][e.low];
                    if(!x.choice){x.choice=make_unique<Choice>(r,step,e.low,s);x.w=e.weight;}
                    auto c=constants.add();
                    copy_n(v,r.goals,constants.row(c));
                    x.choice->bind(e.offer,c+1);
                    return;
                }
                if(!i&&step.choose){emit(e.low,v,e.cut);return;}
                auto out=next.put(e.low);
                for(int g=0;g<r.goals;g++) {
                    if(!step.choose)out[g].include(e.weight,v[g]);
                    else if(v[g].v>out[g].v){out[g]=v[g];out[g].cut=e.cut;}
                }
            });
        };
        if(i==int(a.steps.size())-1){
            vector<Mean> v(r.goals);
            for(auto part:upper)for(uint32_t n=0;n<part->size();n++)if(auto s=part->scores(n)){
                for(int g=0;g<r.goals;g++)v[g]=s[g].result(part->key(n));
                fold(part->key(n),v.data());
            }
        } else for(size_t n=0;n<values.keys.keys.size();n++)fold(values.keys.keys[n],values.means.row(n));
        for(auto& map:selections)for(auto& [k,x]:map){
            auto out=next.put(k);
            for(int g=0;g<r.goals;g++)out[g].include(x.w,x.choice->template calculate<Mean>(g,[&](uint32_t c){return c?constants.row(c-1)[g]:Mean{};}));
        }
        values=move(next);
        if(values.keys.keys.empty())break;
    }
    for(size_t n=0;n<values.keys.keys.size();n++)emit(values.keys.keys[n],values.means.row(n),0);
}

template<class Emit> void paths(const Rules& r,int id,int i,Key k,Emit& emit) {
    auto& a=r.actions[id];
    if(i<0){if(r.legal(a,r.shape(k)))emit(k);return;}
    r.before(a.steps[i],k,[&](Transition e){paths(r,id,i-1,e.low,emit);});
}
