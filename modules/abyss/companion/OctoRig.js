.pragma library

// Cartesian body coordinates, shared with the editable Blender tentacles.
// Chibi proportions are shared with Blender's editable four-tentacle model.
// Short plump arms end in round tips; two extend and wrap during the pull.
var geometry={"tentacles":4,"headSize":66,"headOffset":10,"rootRadius":9.8,"tipRadius":5.2}
// Gentle chibi hug: front arms wrap Aqua's tummy below eyes/mouth; back arms frame lower sides.
// Blender reads these exact cubic control points for its editable shape keys.
var gripWrapPoints=[
    [[-14,-42,-8],[-33,-30,10],[-8,-26,34],[22,-22,22]],
    [[-14,-42,-8],[-32,-16,-18],[-22,-2,-18],[12,2,-8]],
    [[14,-42,-8],[32,-14,-18],[22,0,-18],[-12,4,-6]],
    [[14,-42,-8],[34,-28,10],[10,-22,33],[-22,-20,20]]
]
function easeSmooth(v) {
    const c=Math.max(0,Math.min(1,Number(v)||0))
    return c*c*(3-2*c)
}
function gripControls(index,rise,wrap) {
    const sign=index<2 ? -1 : 1
    const r=easeSmooth(rise), w=easeSmooth(wrap)
    const base=[[sign*14,-42,-8],[sign*24,-40,-10],[sign*26,-36,-10],[sign*22,-34,-8]]
    const raised=[[sign*14,-42,-8],[sign*34,-28,-4],[sign*32,-12,-2],[sign*24,-6,4]]
    const radii=[geometry.rootRadius,9.0,7.2,geometry.tipRadius]
    return base.map((p,i)=>({
        x:p[0]+(raised[i][0]-p[0])*r+(gripWrapPoints[index][i][0]-raised[i][0])*w,
        y:p[1]+(raised[i][1]-p[1])*r+(gripWrapPoints[index][i][1]-raised[i][1])*w,
        z:p[2]+(raised[i][2]-p[2])*r+(gripWrapPoints[index][i][2]-raised[i][2])*w,
        r:radii[i]
    }))
}
function controls(index, curl=1, lift=0, reach=0) {
    const a=(index+.5)*Math.PI*2/geometry.tentacles, x=Math.cos(a), z=Math.sin(a)
    return [
        {x:9.5*x,y:-9.5,z:9.5*z,r:geometry.rootRadius},
        {x:20*x+reach*.25,y:-21.5+lift,z:20*z,r:9.4},
        {x:31*x+reach*.75,y:-24.5+curl*5.5+lift,z:24.5*z,r:7.6},
        {x:28*x+reach,y:-18.5+curl*9.5+lift+reach*.12,z:25.5*z,r:geometry.tipRadius}
    ]
}
function point(points,t) {
    const u=1-t, a=u*u*u,b=3*u*u*t,c=3*u*t*t,d=t*t*t
    return {x:points[0].x*a+points[1].x*b+points[2].x*c+points[3].x*d,
        y:points[0].y*a+points[1].y*b+points[2].y*c+points[3].y*d,
        z:points[0].z*a+points[1].z*b+points[2].z*c+points[3].z*d,
        r:points[0].r*(1-t)+points[3].r*t}
}
