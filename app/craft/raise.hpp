#pragma once
#include <cstring>
#include <functional>
#include <queue>
#include <random>
#include "step.hpp"

// One step forwards, with the same conventions as Rules::before: emit(next,probability,0), or
// emit(same item,probability of the side,code) for every line that can be offered.
template<class Emit> void after(const Rules& r,const Step& t,Key k,Emit emit) {
    auto a=r.shape(k);
    if(t.kind==Erase) {
        if(t.full&&a.total<r.full(a)){emit(k,1.,0);return;}
        if(t.n<0){if(!(a.mask&Locked))emit(r.marker[a.rarity],1.,0);return;}
        if(t.lowest) {
            int last=0;
            for(Key z=k;z;z>>=16) {
                int x=first(z);
                if(x==last||!r.eligible(t,x,a))continue;
                last=x;
                if(double w=r.lowest(k,x);w>1e-12)emit(drop(k,x),w,0);
            }
            return;
        }
        vector<pair<int,int>> xs;
        int count=0;
        for(Key z=k;z;z>>=16) {
            int x=first(z);
            if(!r.eligible(t,x,a))continue;
            count++;
            if(xs.size()&&xs.back().first==x)xs.back().second++;else xs.push_back({x,1});
        }
        if(count<t.n)return;
        double all=combinations(count,t.n);
        function<void(size_t,int,Key,int)> pick=[&](size_t i,int left,Key rest,int ways){
            if(!left){emit(rest,t.choose?1.:ways/all,0);return;}
            if(i==xs.size())return;
            auto [x,copies]=xs[i];
            for(int n=0;n<=min(left,copies);n++){
                pick(i+1,left-n,rest,ways*combinations(copies,n));
                if(n<copies)rest=drop(rest,x);
            }
        };
        pick(0,t.n,k,1);
    } else if(t.kind==SetRarity) {
        if(a.rarity!=t.n&&(t.minimum>>a.rarity&1)&&a.count[0]<=r.cap[t.n][0]&&a.count[1]<=r.cap[t.n][1])emit(r.turned(k,a,t.n),1.,0);
    } else if(t.kind==Add) {
        double w[3]={1,1,0};
        if(t.sidePool>=0) {
            for(int s=0;s<2;s++)w[s]=t.allows(s)?r.sum(a,t.sidePool,s):0;
            double all=w[0]+w[1];
            if(all<=0)return;
            for(int s=0;s<2;s++)w[s]/=all;
        }
        for(int i=1;i<int(r.lines.size());i++) {
            int s=r.lines[i].side,x=8*i+t.flag;
            bool some=r.lines[i].weight[t.pool]>0||(t.more&&r.lines[i].weight[t.extra]>0);
            if(!t.allows(s)||w[s]<=0||!some||!r.fits(a,x))continue;
            if(t.choice())emit(k,t.sidePool>=0?w[s]:1.,x);
            else if(t.sidePool>=0)emit(add(k,x),w[s]*r.weight(a,i,t.pool)/r.sum(a,t.pool,s),0);
            else emit(add(k,x),r.weight(a,i,t.pool)/r.sum(a,t.pool,t.side),0);
        }
    } else if(t.kind==MarkLine) {
        map<Key,int> to;
        int n=0;
        for(Key z=k;z;z>>=16) {
            int x=first(z);Key rest=drop(k,x);
            if(!r.eligible(t,x,a)||(x&t.flag)||!r.fits(r.shape(rest),x|t.flag))continue;
            n++;to[add(rest,x|t.flag)]++;
        }
        if(n>=t.minimum)for(auto [p,ways]:to)emit(p,double(ways)/n,0);
    } else {
        double mass=r.changeMass(k,t);
        map<Key,double> to;
        for(Key z=k;z;z>>=16) {
            int x=first(z);Key rest=drop(k,x);
            if((x&Locked)||!t.allows(r.lines[row(x)].side))continue;
            for(auto& c:t.changes)if(c.from==(x&~7)&&c.w>0&&r.fits(r.shape(rest),c.to|mark(x)))to[add(rest,c.to|mark(x))]+=c.w/mass;
        }
        for(auto [p,w]:to)emit(p,w,0);
    }
}

// What a held item can become, from the likeliest outcomes on. Every item met has a selling
// price; the ones not expanded can only be sold. The graph is Module's, built from the other end.
struct Raise {
    Rules r;
    Nodes nodes;
    Module m;
    vector<double> cost,whole;
    vector<double> sell;
    int expanded=0;
    bool whole_problem=false;                        // for checks: also lossy actions, and several lines at once everywhere
    explicit Raise(istream& in):r(in),nodes(r.goals),m(r,nodes){for(auto& a:r.actions)cost.push_back(a.cost);}

    // Share of the outcomes the rules account for. An action that loses some is not offered.
    double share(uint32_t s) const {return !s?0:s&1?whole[s/2-1]:1;}
    uint32_t forward(int id,int index,Key k) {
        auto& a=r.actions[id];
        k=r.settled(k);
        if(index==int(a.steps.size()))return 2*m.put(k)+2;
        auto& t=a.steps[index];
        uint32_t place=m.base[id]+4*index;
        auto [i,fresh]=m.expression(k,place);
        if(!fresh)return 2*i+3;
        whole.resize(m.exprs.n);
        double total=0;
        struct Way {Key next;double w;int offer;};
        vector<Way> ways;
        after(r,t,k,[&](Key p,double w,int offer){ways.push_back({p,w,offer});});
        auto term=[&](uint32_t s,double w){
            auto n=m.terms.add();
            m.terms[n].w=w;m.terms[n].source=s;
            Module::chain(m.terms,m.exprs[i].terms,m.exprs[i].lastTerm,n);
            m.link(s,i);
        };
        if(ways.size()&&ways[0].offer) {
            for(int s=t.sidePool>=0?0:t.side;s<(t.sidePool>=0?2:t.side+1);s++) {
                uint32_t x=0;
                double w=0;
                for(auto& y:ways)if(t.sidePool<0||r.lines[row(y.offer)].side==s) {
                    if(!x) {
                        x=m.expression(k,place+s+2).first+1;w=y.w;
                        whole.resize(m.exprs.n);
                        m.choices.emplace_back(r,t,k,s);
                        m.exprs[x-1].offer=true;m.exprs[x-1].owner=m.choices.size();
                    }
                    auto next=forward(id,index+1,add(k,y.offer));
                    if(whole_problem?!share(next):share(next)<1-1e-9)continue;
                    m.choices[m.exprs[x-1].owner-1].bind(y.offer,next);
                    m.link(next,x-1);
                }
                if(!x)continue;
                auto& offers=m.choices[m.exprs[x-1].owner-1].offers;
                bool all=offers.size(),some=false;
                for(auto& o:offers){all&=o.input>0;some|=o.input>0;}
                if(whole_problem)all=some;
                whole[x-1]=all;total+=w*all;
                term(2*x+1,w);
            }
        } else for(auto& y:ways) {
            auto next=forward(id,index+1,y.next);
            double part=share(next);
            if(t.choose){if(whole_problem?part>0:part>1-1e-9){total=1;term(next,1);}}
            else if(next){total+=y.w*part;term(next,y.w);}
        }
        m.exprs[i].choose=t.choose;
        whole[i]=total;
        return 2*i+3;
    }
    template<class Reach> void spread(uint32_t s,double p,Reach reach) {
        if(!(s&1)){reach(s/2-1,p);return;}
        auto& e=m.exprs[s/2-1];
        if(e.offer) {
            auto& c=m.choices[e.owner-1];
            for(auto& o:c.offers) {
                auto& pool=c.pools[o.group<0];
                spread(o.input,p*min(1.,(o.group<0?c.more:c.count)*o.weight/pool.total),reach);
            }
        } else for(auto t=e.terms;t;t=m.terms[t-1].next)spread(m.terms[t-1].source,e.choose?p:p*m.terms[t-1].w,reach);
    }
    void allow(uint32_t n,uint32_t s) {
        m.exprs[s/2-1].owner=n+1;
        auto& l=m.links[n];
        (l.options?m.exprs[l.lastOption-1].nextOption:l.options)=s/2;l.lastOption=s/2;
    }
    void expand(Key root,double budget,int states,size_t cells) {
        m.put(root);
        unordered_map<uint32_t,uint32_t> other;
        vector<double> best{1};
        priority_queue<tuple<double,int64_t,uint32_t>> open;
        int64_t turn=0;
        open.push({1,0,0});
        while(!open.empty()&&expanded<states&&nodes.size()<cells) {
            auto [p,_,n]=open.top();open.pop();
            if(m.links[n].expanded)continue;
            m.links[n].expanded=true;expanded++;
            Key k=nodes.key(n);
            auto a=r.shape(k);
            for(int id=0;id<int(r.actions.size());id++) {
                auto& first=r.actions[id].steps[0];
                if(!whole_problem&&n&&first.choose&&first.n>1)continue;       // replacing two lines at once: only on the item itself
                if(cost[id]>budget||!r.legal(r.actions[id],a))continue;
                auto s=forward(id,0,k);
                if(whole_problem?!share(s):share(s)<1-1e-9)continue;
                allow(n,s);
                best.resize(nodes.size());
                spread(s,p,[&](uint32_t to,double q){
                    if(q>best[to]){best[to]=q;if(!m.links[to].expanded)open.push({q,--turn,to});}
                });
            }
        }
    }
    void solve(const double* prices,double heavier) {
        sell.assign(prices,prices+nodes.size());
        for(size_t i=0;i<cost.size();i++)r.actions[i].cost=cost[i]*heavier;
        vector<Answer> from;
        for(double v:sell)from.insert(from.end(),r.goals,Answer{v,1,0,-2});
        settle(from);
    }
    // The chosen actions of an item as rows of a linear problem.
    void chosen(uint32_t n,Module::Linear& policy) {
        auto s=nodes.scores(n);
        for(int g=0;g<r.goals;g++)if(s[g].action>=0) {
            for(auto [to,w]:outcomes(option(n,s[g].action),g))if(auto t=nodes.scores(to)+g;t->v>0)policy.edges.push_back({t,w});
            policy.rows.push_back({&s[g],r.actions[s[g].action].cost,policy.edges.size()});
        }
    }
    // from: what each item is worth, by goal, if nothing more is done to it.
    void settle(const vector<Answer>& from) {
        nodes.answers.clear();
        fill(nodes.at.begin(),nodes.at.end(),0);
        double top=0;
        for(uint32_t n=0;n<nodes.size();n++) {
            auto s=nodes.open(n);
            copy_n(&from[n*r.goals],r.goals,s);
            for(int g=0;g<r.goals;g++)top=max(top,s[g].v);
        }
        for(uint32_t i=0;i<m.exprs.n;i++)m.exprs[i].dirty=true;
        m.queue.clear();
        for(uint32_t n=nodes.size();n-->0;){m.links[n].pending=false;if(m.links[n].expanded)m.schedule(n);}
        vector<uint32_t> work,active;
        vector<char> listed(nodes.size());
        vector<Answer> best(r.goals);
        for(int round=1;!m.queue.empty();round++) {
            work.clear();work.swap(m.queue);
            for(auto n:work)m.links[n].pending=false;
            for(auto n:work) {
                auto s=nodes.scores(n);
                copy_n(s,r.goals,best.begin());
                m.evaluate(n,best.data());
                bool up=false;
                for(int g=0;g<r.goals;g++)if(best[g].v>s[g].v+1e-6*top){s[g]=best[g];up=true;}
                if(!up)continue;
                m.invalidateList(m.links[n].parents);
                if(round>4&&!listed[n]){listed[n]=true;active.push_back(n);}
            }
            // Repeating an action until it works gains a little each time round. Follow the
            // chosen actions to the end instead.
            if(round%4==0&&!active.empty()) {
                Module::Linear policy;
                for(auto n:active)chosen(n,policy);
                for(int pass=0;pass<1000&&policy.improve(false)>1e-11;pass++){}
                for(auto n:active){m.invalidateList(m.links[n].parents);m.schedule(n);listed[n]=false;}
                active.clear();
            }
        }
        Module::Linear policy;
        for(uint32_t n=0;n<nodes.size();n++)chosen(n,policy);
        for(int pass=0;pass<5000&&policy.improve(true)>1e-11;pass++){}
        for(uint32_t i=0;i<m.exprs.n;i++)m.exprs[i].dirty=true;
    }
    uint32_t option(uint32_t n,int id) {
        for(auto o=m.links[n].options;o;o=m.exprs[o-1].nextOption)if(m.action[m.exprs[o-1].place]==id)return 2*o+1;
        throw runtime_error("no such action");
    }
    // Where an action leads, given what is taken from each choice.
    map<uint32_t,double> outcomes(uint32_t source,int g) {
        map<uint32_t,double> to;
        map<pair<int,uint32_t>,double> open;         // in the order of the steps: many ways lead to the same item, and it is looked at once
        auto meet=[&](uint32_t s,double w){
            if(!s)return;
            if(s&1)open[{m.stage[m.exprs[s/2-1].place],s}]+=w;
            else to[s/2-1]+=w;
        };
        meet(source,1);
        while(!open.empty()) {
            auto [at,w]=*open.begin();
            open.erase(open.begin());
            m.calculate(at.second/2-1);
            m.each(at.second/2-1,g,[&](uint32_t t,double x){meet(t,w*x);});
        }
        return to;
    }
    // From the first item: do `id`, then the best thing each time. Items sold at the end, with
    // their probability and the money spent on the way there (weighted by it).
    struct End {double p,spent;};
    bool guessed=false;                              // did the last flow rest on a chance without a source
    map<uint32_t,End> flow(int id,int g) {
        struct Edge {uint32_t to;double w;};
        vector<uint32_t> items;
        vector<int> acts;
        vector<size_t> from{0};
        vector<Edge> edges;
        unordered_map<uint32_t,uint32_t> at;
        auto place=[&](uint32_t n){
            auto [it,fresh]=at.try_emplace(n,items.size());
            if(fresh){items.push_back(n);acts.push_back(nodes.scores(n)[g].action);}
            return it->second;
        };
        guessed=r.actions[id].guess;
        vector<Edge> start;
        for(auto [n,w]:outcomes(option(0,id),g))start.push_back({place(n),w});
        for(size_t i=0;i<items.size();i++) {
            if(acts[i]>=0) {
                guessed|=r.actions[acts[i]].guess;
                for(auto [n,w]:outcomes(option(items[i],acts[i]),g))edges.push_back({place(n),w});
            }
            from.push_back(edges.size());
        }
        vector<End> on(items.size()),done(items.size());
        for(auto& e:start){on[e.to].p+=e.w;on[e.to].spent+=e.w*cost[id];}
        double left=1;
        for(int round=0;left>1e-9&&round<100000;round++) {
            left=0;
            for(size_t i=0;i<items.size();i++) {
                End x=on[i];
                if(!x.p)continue;
                on[i]={};
                if(acts[i]<0){done[i].p+=x.p;done[i].spent+=x.spent;continue;}
                left+=x.p;
                for(size_t j=from[i];j<from[i+1];j++) {
                    auto& to=on[edges[j].to];
                    to.p+=edges[j].w*x.p;to.spent+=edges[j].w*(x.spent+x.p*cost[acts[i]]);
                }
            }
        }
        map<uint32_t,End> ends;
        for(size_t i=0;i<items.size();i++)if(double p=done[i].p+on[i].p;p>0)ends[items[i]]={p,done[i].spent+on[i].spent};
        return ends;
    }
};

#pragma pack(push,1)
struct Row {Key key;int goal,action;double v,p,c;Key example,cut;};            // as written by solve
#pragma pack(pop)
struct Rows {                                        // in the order of their keys
    const Row* at;
    long long n;
    const Row* find(Key k) const {
        auto row=lower_bound(at,at+n,k,[](const Row& a,Key b){return a.key<b;});
        return row!=at+n&&row->key==k?row:nullptr;
    }
};

// The best way on from held items, whose lines have exact levels, over a table solved without them. An item that has lost
// those lines, or fractured them, is worth what the table says (Rules::settled). Of the others only those the chosen actions
// lead to often enough are looked at; the rest count as their common form in the table.
struct Exact {
    Raise x;
    vector<Rows> table;                              // by goal
    Index<vector<double>> ends;
    vector<Answer> from;
    vector<Row> found;
    Exact(istream& in,const void** rows,const long long* counts,const void* roots,int n,double seldom,int most):x(in) {
        auto& r=x.r;auto& m=x.m;auto& nodes=x.nodes;
        x.whole_problem=true;
        for(int g=0;g<r.goals;g++)table.push_back({(const Row*)rows[g],counts[g]});
        int finished;in>>finished;
        for(int i=0;i<finished;i++) {
            auto& v=ends[readKey(in)];v.resize(r.goals);
            for(auto& e:v)in>>e;
        }
        vector<uint32_t> start;
        for(int i=0;i<n;i++) {
            Key k;
            memcpy(&k,(const char*)roots+i*sizeof k,sizeof k);
            start.push_back(m.put(k));
        }
        for(auto i:start)expand(i);
        vector<vector<uint32_t>> met(r.goals);
        vector<uint32_t> next;
        do {
            guess();
            x.settle(from);
            next.clear();
            for(int g=0;g<r.goals;g++) {
                auto often=follow(start,g,met[g]);
                for(size_t i=0;i<met[g].size();i++)if(often[i]>=seldom&&!m.links[met[g][i]].expanded)next.push_back(met[g][i]);
            }
            if(x.expanded+int(next.size())>most)next.clear();
            for(auto i:next)expand(i);
        } while(!next.empty());
        for(int g=0;g<r.goals;g++) {
            unordered_map<uint32_t,Trail> trails;
            for(auto i:met[g])if(m.links[i].expanded) {
                auto& s=nodes.scores(i)[g];
                auto t=s.action>=0?m.trace(x.option(i,s.action),g,&trails):Trail{};
                found.push_back({nodes.key(i),g,s.action,s.v,s.p,s.c,t.example,t.cut});
            }
            for(uint32_t i=0;i<nodes.size();i++)if(m.links[i].expanded&&nodes.scores(i)[g].v<=0)found.push_back({nodes.key(i),g,-1,0,0,0,0,0});
        }
    }
    bool held(uint32_t i) const {return x.r.common(x.nodes.key(i))!=x.nodes.key(i);}
    // The held items of worth that the chosen actions lead to, and how often each is come by on the way from a start.
    vector<double> follow(const vector<uint32_t>& start,int g,vector<uint32_t>& met) {
        struct Edge {uint32_t to;double w;};
        vector<vector<Edge>> edges;
        vector<double> often,on;
        unordered_map<uint32_t,uint32_t> at;
        met.clear();
        auto place=[&](uint32_t i){
            auto [it,fresh]=at.try_emplace(i,met.size());
            if(fresh){met.push_back(i);often.push_back(0);on.push_back(0);}
            return it->second;
        };
        auto worth=[&](uint32_t i){return held(i)&&x.nodes.scores(i)[g].v>0;};
        for(auto i:start)if(worth(i))on[place(i)]=1;
        for(size_t j=0;j<met.size();j++) {
            edges.emplace_back();
            auto i=met[j];
            int a=x.nodes.scores(i)[g].action;
            if(x.m.links[i].expanded&&a>=0)for(auto [to,w]:x.outcomes(x.option(i,a),g))if(worth(to))edges[j].push_back({place(to),w});
        }
        double left=1;
        for(int round=0;left>1e-6&&round<10000;round++) {
            left=0;
            for(size_t j=0;j<met.size();j++)if(double p=on[j];p>0) {
                on[j]=0;often[j]+=p;
                for(auto& e:edges[j]){on[e.to]+=p*e.w;left+=p*e.w;}
            }
        }
        return often;
    }
    void guess() {
        for(uint32_t i=from.size()/x.r.goals;i<x.nodes.size();i++)for(int g=0;g<x.r.goals;g++) {
            auto row=table[g].find(x.r.common(x.nodes.key(i)));
            from.push_back(row?Answer{row->v,row->p,row->c,-2}:Answer{});
        }
    }
    void expand(uint32_t i) {
        if(x.m.links[i].expanded)return;
        x.m.links[i].expanded=true;x.expanded++;
        guess();
        const Key k=x.nodes.key(i);
        auto end=ends.find(x.r.common(k));
        for(int g=0;g<x.r.goals;g++)from[i*x.r.goals+g]=end==ends.end()?Answer{}:Answer{end->second[g],1,0,-2};
        auto a=x.r.shape(k);
        for(int id=0;id<int(x.r.actions.size());id++)if(x.r.legal(x.r.actions[id],a))
            if(auto s=x.forward(id,0,k);x.share(s))x.allow(i,s);
    }
};

// Crafting for real, many times over: from one item, always the action the solved table chose.
struct Walk {
    struct Edge {uint32_t from;int64_t to;double w;long long count=0;};      // to -1: nothing of worth, given up
    Raise x;
    vector<int> action;
    vector<Edge> edges;
    vector<size_t> first;
    vector<double> spent;
    vector<char> done;
    Walk(istream& in,Key root,const vector<Rows>& tables,int g,size_t most,int runs):x(in) {
        auto& nodes=x.nodes;auto& m=x.m;auto& r=x.r;
        x.whole_problem=true;
        m.put(root);
        unordered_map<uint32_t,uint32_t> other;
        vector<double> value;
        for(uint32_t i=0;i<nodes.size();i++) {
            if(nodes.size()>most)throw runtime_error("too many items to walk");
            Key k=nodes.key(i);
            const Row* row=nullptr;
            for(auto& t:tables)if(!row)row=t.find(k);
            if(Key c=r.common(k);!row&&c!=k) {                 // its exact levels were not looked at (Exact): goes on as its common form
                for(auto& t:tables)if(!row)row=t.find(c);
                action.push_back(-1);value.push_back(row?row->v:0);
                other[i]=m.put(c);
                continue;
            }
            action.push_back(row?row->action:-1);value.push_back(row?row->v:0);
            if(action[i]<0)continue;
            auto s=x.forward(action[i],0,k);
            m.exprs[s/2-1].owner=i+1;
            m.links[i].options=m.links[i].lastOption=s/2;
        }
        for(uint32_t i=0;i<nodes.size();i++)nodes.open(i)[g]=Answer{value[i],0,0,action[i]};
        for(uint32_t i=0;i<nodes.size();i++) {
            first.push_back(edges.size());
            if(action[i]<0)continue;
            double left=1;
            for(auto [to,w]:x.outcomes(x.option(i,action[i]),g))if(value[to]>0) {
                auto it=other.find(to);
                edges.push_back({i,it==other.end()?to:it->second,w});left-=w;
            }
            if(left>1e-12)edges.push_back({i,-1,left});
        }
        first.push_back(edges.size());
        mt19937_64 luck(1);
        uniform_real_distribution<double> roll(0,1);
        for(int run=0;run<runs;run++) {
            double cost=0;
            int64_t at=0;
            for(long long step=0;at>=0&&action[at]>=0;step++) {
                if(step>10000000)throw runtime_error("a walk does not end");
                cost+=x.cost[action[at]];
                double u=roll(luck);
                size_t e=first[at];
                while(e+1<first[at+1]&&(u-=edges[e].w)>=0)e++;
                edges[e].count++;at=edges[e].to;
            }
            spent.push_back(cost);done.push_back(at>=0);
        }
    }
};

// Compares both directions over all given items. Returns how many links there are.
inline long long mirror(const Rules& r,const vector<Key>& items) {
    long long links=0;
    for(auto& a:r.actions)for(auto& t:a.steps) {
        map<tuple<Key,Key,int>,double> one,two;
        for(Key k:items) {
            after(r,t,k,[&](Key p,double w,int offer){one[{k,p,offer}]+=w;});
            r.before(t,k,[&](Transition e){two[{e.low,e.offer?e.low:k,e.offer}]=e.weight;});
        }
        for(auto& [x,w]:one) {
            auto it=two.find(x);
            Key end=get<2>(x)?add(get<1>(x),get<2>(x)):get<1>(x);
            if(it==two.end()){if(find(items.begin(),items.end(),end)!=items.end())throw runtime_error("only forwards");continue;}
            if(abs(it->second-w)>1e-12)throw runtime_error("probabilities differ");
            links++;two.erase(it);
        }
        for(auto& [x,w]:two)if(find(items.begin(),items.end(),get<0>(x))!=items.end())throw runtime_error("only backwards");
    }
    return links;
}
