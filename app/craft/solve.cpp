#ifndef _WIN32
#include <malloc.h>
#endif
#include "step.hpp"

struct Component {
    const Rules& r;
    Nodes nodes;
    long long visits=0;
    int rounds=0;
    explicit Component(const Rules& rules):r(rules),nodes(rules.goals){}

    // Follows the chosen actions of the whole component to the end, then looks again above every raised value.
    void settle(Module& module){
        module.refresh();
        Module::Linear policy;
        for(uint32_t n=0;n<nodes.size();n++)if(nodes.positive(n))module.freeze(n,policy,false);
        vector<double> before;
        for(auto& a:nodes.answers)before.push_back(a.v);
        const double enough=max(r.least,policy.improve(false)/1000);
        while(policy.improve(false)>enough){}
        for(uint32_t n=0;n<nodes.size();n++)if(auto s=nodes.scores(n)){
            auto old=&before[s-nodes.answers.data()];
            for(int g=0;g<r.goals;g++)if(s[g].v>old[g]+r.least){module.upstream(n,false);break;}
        }
    }
    void sweep(Module& module,bool all){
        vector<uint32_t> work;
        vector<Answer> found;
        for(uint32_t n=0;n<nodes.size();n++)if(all||nodes.positive(n))module.schedule(n);
        int round=0;
        while(!module.queue.empty()){
            round++;rounds++;
            work.clear();work.swap(module.queue);
            for(auto n:work)module.links[n].pending=false;
            visits+=work.size();
            bool repeat=false;
            module.refresh();
            found.assign(work.size()*r.goals,Answer{});
            #pragma omp parallel for schedule(dynamic,64) if(work.size()>1000)
            for(size_t i=0;i<work.size();i++){
                if(auto s=nodes.scores(work[i]))copy_n(s,r.goals,&found[i*r.goals]);
                module.evaluate(work[i],&found[i*r.goals]);
            }
            for(size_t i=0;i<work.size();i++){
                auto n=work[i];
                auto best=&found[i*r.goals];
                bool changed=!module.links[n].expanded&&(all||nodes.positive(n));
                for(int g=0;g<r.goals;g++){
                    auto s=nodes.scores(n);
                    double old=s?s[g].v:0;
                    if(best[g].v>max(old,r.floor)){changed|=best[g].v-old>r.least||!old;nodes.open(n)[g]=best[g];}
                }
                if(changed){
                    module.upstream(n,!module.links[n].expanded);
                    if(all)repeat=true;
                    module.links[n].expanded=true;
                }
            }
            if(repeat)for(uint32_t n=0;n<nodes.size();n++)module.schedule(n);
            if(!all&&round%4==0&&!module.queue.empty())settle(module);
        }
    }
    void run(bool all){
        Module::Linear policy;
        {
            Module module(r,nodes,true);
            sweep(module,all);
            for(uint32_t n=0;n<nodes.size();n++)module.freeze(n,policy,true);
        }                                             // the graph is gone before the last passes
        while(policy.improve(false)>r.least){}
        while(policy.improve(true)>1e-10){}
        nodes.keep();
    }
};

void writeRow(ofstream& f,Key k,int g,const Answer& a) {
    f.write((char*)&k,sizeof k);
    f.write((char*)&g,sizeof g);
    f.write((const char*)&a.action,sizeof a.action);
    f.write((const char*)&a.v,sizeof(double));
    f.write((const char*)&a.p,sizeof(double));
    f.write((const char*)&a.c,sizeof(double));
    f.write((const char*)&a.example,sizeof(Key));
    f.write((const char*)&a.cut,sizeof(Key));
}
void execute(const char* data,const char* path,int mode){
    istringstream in(data);
    in.exceptions(ios::badbit|ios::failbit);
    Rules r(in);
    map<Key,Component> parts;
    auto part=[&](Key k)->Component&{return parts.try_emplace(locks(k),r).first->second;};
    int seeds;in>>seeds;
    for(int i=0;i<seeds;i++){
        Key k=readKey(in);
        auto& nodes=part(k).nodes;
        auto n=nodes.put(k);
        for(int g=0;g<r.goals;g++){
            double v;in>>v;
            if(v>0)nodes.open(n)[g]=Answer{v,1,0,-2};
            r.least=max(r.least,v*1e-7);
        }
    }
    ofstream f;
    f.exceptions(ios::badbit|ios::failbit);
    f.open(path,ios::binary);
    if(mode==2){
        for(auto& [l,c]:parts)for(Key k:c.nodes.keys.keys)
            for(int id=0;id<int(r.actions.size());id++){
                auto emit=[&](Key p){f<<digits(p)<<" "<<digits(k)<<" "<<id<<"\n";};
                paths(r,id,int(r.actions[id].steps.size())-1,k,emit);
            }
        return;
    }
    int probes;in>>probes;
    vector<pair<Key,int>> requests;
    vector<vector<Answer>> answers(probes,vector<Answer>(r.goals));
    for(int i=0;i<probes;i++){
        Key k=readKey(in);int id;in>>id;
        requests.emplace_back(k,id);
    }
    const Key root=readKey(in);                      // only items with all of these fractured lines are asked for
    in>>r.floor;
    auto wanted=[&](Key k){
        k=locks(k);
        for(Key x=root;x;x>>=16){
            Key y=k;
            while(y&&first(y)!=first(x))y>>=16;
            if(!y)return false;
            k=drop(k,first(x));
        }
        return true;
    };
    if(root)erase_if(parts,[&](auto& x){return !wanted(x.first);});
    vector<vector<Nodes*>> solved(r.capacity+1);
    for(int level=r.capacity;level>=0;level--){
        for(int id=0;id<int(r.actions.size());id++){
            auto& a=r.actions[id];
            int higher=level+a.gain;
            if(higher<=level||higher>r.capacity||solved[higher].empty())continue;
            if(!a.permitsLevel(level))continue;
            Component* target=nullptr;
            transfer(r,id,solved[higher],[&](Key k,const Mean* v,Key cut){
                for(int i=0;i<probes;i++)if(requests[i]==pair{k,id})
                    for(int g=0;g<r.goals;g++)if(r.may(g,id))answers[i][g].accept(v[g],a.cost,id);
                // Most arrivals cost more than they bring. Those are never stored.
                if(mode!=1&&none_of(v,v+r.goals,[&](auto& m){return m.v>a.cost+r.floor;}))return;
                if(root&&!wanted(k))return;
                if(!target||level)target=&part(k);
                auto n=target->nodes.put(k);
                for(int g=0;g<r.goals;g++)if(r.may(g,id)&&v[g].v>a.cost+r.floor){
                    auto& s=target->nodes.open(n)[g];
                    auto old=s.v;
                    s.accept(v[g],a.cost,id);
                    if(cut&&s.v>old)s.cut=cut;
                }
            });
        }
        vector<Component*> jobs;
        for(auto& [l,c]:parts)if(sizeOf(l)==level)jobs.push_back(&c);
        if(jobs.empty())continue;
        sort(jobs.begin(),jobs.end(),[](auto a,auto b){return a->nodes.size()>b->nodes.size();});
        size_t large=0;                               // these share the workers inside, the others get one each
        while(large<jobs.size()&&(jobs[large]->nodes.size()>20000||jobs.size()==1))jobs[large++]->run(mode==1);
        #pragma omp parallel for schedule(dynamic)
        for(size_t i=large;i<jobs.size();i++)jobs[i]->run(mode==1);
#ifndef _WIN32
        malloc_trim(0);                               // each worker keeps what it freed otherwise
#endif
        for(auto c:jobs)solved[level].push_back(&c->nodes);
    }
    for(auto& [l,c]:parts)for(uint32_t n=0;n<c.nodes.size();n++)if(auto s=c.nodes.scores(n))
        for(int g=0;g<r.goals;g++)if(s[g].v>0)writeRow(f,c.nodes.key(n),g,s[g]);
    for(int i=0;i<probes;i++){
        auto [k,id]=requests[i];
        if(!r.actions[id].gain) {
            auto& c=part(k);
            Module probe(r,c.nodes);
            for(uint32_t n=0,all=c.nodes.size();n<all;n++)if(c.nodes.positive(n))
                probe.connect(id,int(r.actions[id].steps.size())-1,c.nodes.key(n),2*n+2);
            probe.evaluate(probe.put(k),answers[i].data());
        }
        for(int g=0;g<r.goals;g++)writeRow(f,k,-1-i*r.goals-g,answers[i][g]);
    }
    f.close();
}
extern "C" const char* solve(const char* data,const char* path,int mode){
    static string error;
    try{execute(data,path,mode);return nullptr;}
    catch(const exception& e){error=e.what();return error.c_str();}
}

#include "raise.hpp"
template<class F> long long guard(F f) {
    try{return f();}
    catch(const exception& e){fprintf(stderr,"%s\n",e.what());return -1;}
}
template<class Table,class Read> long long put(const Table& rows,int* node,double* p,double* q,long long room,Read read) {
    long long i=0;
    for(auto& [n,x]:rows) {
        if(i>=room)throw runtime_error("no room");
        auto [a,b]=read(x);
        node[i]=n;p[i]=a;if(q)q[i]=b;
        i++;
    }
    return i;
}
extern "C" {
void* raise_open(const char* data,const char* root,double budget,int states,long long cells,int whole) {
    try{
        istringstream in(data),key(root);
        in.exceptions(ios::badbit|ios::failbit);
        auto x=make_unique<Raise>(in);
        x->whole_problem=whole;
        x->expand(readKey(key),budget,states,cells);
        return x.release();
    } catch(const exception& e){fprintf(stderr,"%s\n",e.what());return nullptr;}
}
void set_threads(int n){omp_set_num_threads(n);}
void raise_close(void* h){delete (Raise*)h;}
long long raise_size(void* h){return ((Raise*)h)->nodes.size();}
int raise_guessed(void* h){return ((Raise*)h)->guessed;}
int raise_expanded(void* h){return ((Raise*)h)->expanded;}
void raise_keys(void* h,void* out){auto& k=((Raise*)h)->nodes.keys.keys;copy(k.begin(),k.end(),(Key*)out);}
long long raise_solve(void* h,const double* sell,double heavier){return guard([&]{((Raise*)h)->solve(sell,heavier);return 0;});}
void raise_values(void* h,int g,double* v,int* action) {
    auto& n=((Raise*)h)->nodes;
    for(uint32_t i=0;i<n.size();i++){auto& s=n.scores(i)[g];v[i]=s.v;action[i]=s.action;}
}
// The actions the first item allows, with the value each would lead to.
long long raise_first(void* h,int g,int* id,double* v,double* c,long long room) {
    return guard([&]{
        auto& x=*(Raise*)h;
        long long i=0;
        for(auto o=x.m.links[0].options;o;o=x.m.exprs[o-1].nextOption) {
            int a=x.m.action[x.m.exprs[o-1].place];
            if(!x.r.may(g,a))continue;
            if(i>=room)throw runtime_error("no room");
            x.m.calculate(o-1);
            auto& s=x.m.cache.row(o-1)[g];double each=x.r.actions[a].cost;
            id[i]=a;v[i]=s.v-each;c[i++]=(s.c+each)*x.cost[a]/each;
        }
        return i;
    });
}
long long raise_flow(void* h,int g,int id,int* node,double* p,double* spent,long long room) {
    return guard([&]{return put(((Raise*)h)->flow(id,g),node,p,spent,room,[](auto& e){return pair{e.p,e.spent};});});
}
long long raise_outcomes(void* h,int g,int from,int id,int* node,double* p,long long room) {
    return guard([&]{auto& x=*(Raise*)h;return put(x.outcomes(x.option(from,id),g),node,p,(double*)nullptr,room,[](auto& w){return pair{w,0.};});});
}
// rows, n: one table after another, each in the order of its keys.
void* walk_open(const char* data,const char* root,const void** rows,const long long* n,int tables,int g,long long most,int runs) {
    try{
        istringstream in(data),key(root);
        in.exceptions(ios::badbit|ios::failbit);
        vector<Rows> all;
        for(int i=0;i<tables;i++)all.push_back({(const Row*)rows[i],n[i]});
        return new Walk(in,readKey(key),all,g,most,runs);
    } catch(const exception& e){fprintf(stderr,"%s\n",e.what());return nullptr;}
}
// rows, n: the table of each goal. roots: the items asked for.
void* exact_open(const char* data,const void** rows,const long long* n,const void* roots,int count,double seldom,int most) {
    try{
        istringstream in(data);
        in.exceptions(ios::badbit|ios::failbit);
        return new Exact(in,rows,n,roots,count,seldom,most);
    } catch(const exception& e){fprintf(stderr,"%s\n",e.what());return nullptr;}
}
void exact_close(void* h){delete (Exact*)h;}
long long exact_size(void* h){return ((Exact*)h)->found.size();}
void exact_read(void* h,void* out){auto& x=((Exact*)h)->found;copy(x.begin(),x.end(),(Row*)out);}
void walk_close(void* h){delete (Walk*)h;}
void walk_size(void* h,long long* n){auto& x=*(Walk*)h;n[0]=x.action.size();n[1]=x.edges.size();}
void walk_read(void* h,void* keys,int* action,long long* edges,double* spent,char* done) {
    auto& x=*(Walk*)h;
    auto& k=x.x.nodes.keys.keys;
    copy(k.begin(),k.end(),(Key*)keys);copy(x.action.begin(),x.action.end(),action);
    for(auto& e:x.edges){*edges++=e.from;*edges++=e.to;*edges++=e.count;}
    copy(x.spent.begin(),x.spent.end(),spent);copy(x.done.begin(),x.done.end(),done);
}
long long mirror_check(const char* data) {
    return guard([&]{
        istringstream in(data);
        in.exceptions(ios::badbit|ios::failbit);
        Rules r(in);
        int n;in>>n;
        vector<Key> items(n);
        for(auto& k:items){k=readKey(in);double v;for(int g=0;g<r.goals;g++)in>>v;}
        return mirror(r,items);
    });
}
}
