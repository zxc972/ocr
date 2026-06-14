import { createRouter, createWebHistory } from "vue-router";

const Home = () => import("../views/Home.vue");
const Editor = () => import("../views/Editor.vue");
const Preview = () => import("../views/Preview.vue");
const Extract = () => import("../views/Extract.vue");

export default createRouter({
  history: createWebHistory(),
  routes: [
    { path: "/", name: "home", component: Home },
    { path: "/extract", name: "extract", component: Extract },
    { path: "/upload", redirect: "/" },
    { path: "/edit/:id", name: "editor", component: Editor, props: true },
    {
      path: "/preview/:kind/:id",
      name: "preview",
      component: Preview,
      props: true,
    },
    {
      path: "/detail/:id",
      redirect: (to) => ({
        name: "preview",
        params: { kind: "disk", id: String(to.params.id) },
      }),
    },
  ],
});
