(function(){
  var snap={exists:false,data:function(){return {};},docs:[],forEach:function(){},size:0,empty:true,id:'x'};
  function Q(){ var q={}; ['collection','doc','where','orderBy','limit','startAfter'].forEach(function(k){q[k]=function(){return Q();};});
    q.get=function(){return Promise.resolve(snap);}; q.set=q.update=q.delete=function(){return Promise.resolve();}; q.add=function(){return Promise.resolve({id:'n'});};
    q.onSnapshot=function(cb){ setTimeout(function(){try{cb(snap);}catch(e){console.error('snapcb',e);}},10); return function(){}; }; return q; }
  var auth={onAuthStateChanged:function(cb){ setTimeout(function(){cb(window.__FAKEUSER__?{email:window.__FAKEUSER__}:null);},50); },
    setPersistence:function(){return Promise.resolve();},signOut:function(){},signInWithEmailAndPassword:function(){return Promise.resolve();}};
  window.firebase={initializeApp:function(){},firestore:function(){return Q();},auth:function(){return auth;}};
  window.firebase.auth.Auth={Persistence:{LOCAL:'local'}};
  window.firebase.firestore.FieldValue={serverTimestamp:function(){return Date.now();},arrayUnion:function(){},increment:function(){}};
})();
