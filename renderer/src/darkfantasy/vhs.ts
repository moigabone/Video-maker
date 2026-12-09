// Passe VHS appliquée à la scène (texture S) : légère courbure, tremblement des lignes, bande de
// tracking qui défile, couleurs qui bavent, traînée horizontale, bruit, noirs relevés, vignette.
// Uniformes : S (scène), R (résolution de sortie), T (temps en secondes), A (intensité 0..1).
export const VHS_FRAG = `precision highp float;
uniform sampler2D S;uniform vec2 R;uniform float T;uniform float A;
float h(vec2 p){return fract(sin(dot(p,vec2(12.9898,78.233)))*43758.5453);}
void main(){
 vec2 uv=gl_FragCoord.xy/R;vec2 c=uv-.5;
 uv=.5+c*(1.+.03*A*dot(c,c));
 float line=floor(uv.y*R.y/3.);
 float j=(h(vec2(line,floor(T*30.)))-.5)*.0012*A;
 float band=fract(uv.y*.6-T*.07);float tb=smoothstep(0.,.015,band)*smoothstep(.05,.015,band)*A;
 j+=tb*.007*(h(vec2(line,floor(T*30.)+1.))-.3);
 uv.x+=j;
 float ca=.0022*A;
 vec3 col=vec3(texture2D(S,uv+vec2(ca,0.)).r,texture2D(S,uv).g,texture2D(S,uv-vec2(ca,0.)).b);
 vec3 sm=vec3(0.);for(int i=1;i<=4;i++)sm+=texture2D(S,uv-vec2(float(i)*.0016,0.)).rgb;sm/=4.;
 col=mix(col,max(col,sm),.35*A);
 col+=(h(gl_FragCoord.xy+fract(T)*91.)-.5)*.055*A;
 col+=tb*.07*h(vec2(floor(gl_FragCoord.x*.08),line));
 float l=dot(col,vec3(.299,.587,.114));col=mix(col,mix(vec3(l),col,.88)*.95+.022,A);
 col*=1.-.35*A*pow(length(c)*1.25,2.5);
 if(uv.x<0.||uv.x>1.||uv.y<0.||uv.y>1.)col=vec3(0.);
 gl_FragColor=vec4(col,1.);}`;
