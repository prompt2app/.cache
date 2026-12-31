---
name: jeecgboot
description: Conventions, file layout and exact templates for building a business system as a JeecgBoot 3.9.6 module (Spring Boot backend module + jeecgboot-vue3 pages + menu/permission SQL), taken from the official JeecgBoot 3.9.6 source. Use whenever the request mentions JeecgBoot / jeecg, or the project has a jeecg-module-* folder.
---

# JeecgBoot 3.9.6 module — rules and structure

Written from the official JeecgBoot v3.9.6 source (github.com/jeecgboot/JeecgBoot, tag v3.9.6) and its own code
generator templates. The factory checks every rule below: it merges the module into the official source, compiles it,
runs the SQL on a fresh JeecgBoot database, starts the backend and calls every list API as `admin`. Anything that
breaks these rules fails the build.

## 0. The official source is next to you — copy from it, do not write from memory

When `../jeecgboot-ref/` exists it is the untouched official JeecgBoot 3.9.6 source (read it, never change it, never
copy it into the project). Before writing each kind of file, open the matching official one and follow it:

| You write | Copy the shape of |
|---|---|
| module `pom.xml` | `../jeecgboot-ref/jeecg-boot/jeecg-boot-module/jeecg-module-demo/pom.xml` |
| entity / mapper / service / controller | `../jeecgboot-ref/jeecg-boot/jeecg-boot-module/jeecg-module-demo/src/main/java/org/jeecg/modules/demo/test/` (`JeecgDemo*`), and the code generator templates in `../jeecgboot-ref/jeecg-boot/jeecg-module-system/jeecg-system-biz/src/main/resources/jeecg/code-template-online/default/one/java/` (`controller/`, `entity/`, `service/`, `mapper/`) |
| master–detail (一对多) | the same templates under `.../code-template-online/default/onetomany/java/` and `JeecgOrderMain*` in the demo module |
| vue3 list page / data / api / modal / form | templates `.../code-template-online/default/one/java/${bussiPackage}/${entityPackage}/vue3/` and the rendered pages `../jeecgboot-ref/jeecgboot-vue3/src/views/openapi/` (`OpenApiList.vue`, `OpenApi.data.ts`, `OpenApi.api.ts`, `components/OpenApiModal.vue`) |
| menu + button permission SQL | `.../code-template-online/common/sql/menu_insert.ftl` |
| dictionaries | `sys_dict` / `sys_dict_item` rows in `../jeecgboot-ref/jeecg-boot/db/jeecgboot-mysql-5.7.sql` |
| a class you want to use (`Result`, `QueryGenerator`, `ISysBaseAPI`, `LoginUser`, `JeecgController`, `@Dict`, `@AutoLog`…) | `grep -rn "class <Name>\|interface <Name>" ../jeecgboot-ref/jeecg-boot --include=*.java` — use the real package and real method signatures |

Never invent a JeecgBoot class, annotation, component or API: if `grep` does not find it in `../jeecgboot-ref`, it
does not exist. (Without `../jeecgboot-ref`, follow this file exactly.)

## 1. Layout of the project (same paths as the official tree)

```
jeecg-boot/
  jeecg-boot-module/
    jeecg-module-<slug>/                     # the backend module, next to the official jeecg-module-demo
      pom.xml
      src/main/java/org/jeecg/modules/<slug>/
        controller/  entity/  mapper/  mapper/xml/  service/  service/impl/  vo/  (rule/ util/ if needed)
  sql/                                       # (or db/<slug>/) run in name order on the jeecg-boot database
    01_<slug>_schema.sql                     # CREATE TABLE …
    02_<slug>_dict.sql                       # sys_dict + sys_dict_item
    03_<slug>_menu.sql                       # sys_permission + sys_role_permission (admin)
    04_<slug>_demo_data.sql                  # optional sample rows
jeecgboot-vue3/
  src/views/<slug>/<entity>/
    <Entity>List.vue
    <Entity>.data.ts
    <Entity>.api.ts
    components/<Entity>Modal.vue
    components/<Entity>Form.vue              # optional, as in the vue3 templates
docs/  README.md  …                          # the project docs (CLAUDE.md "Project documentation")
uniapp/                                      # only the small 演示版 for the website preview (CLAUDE.md)
```

`<slug>`: lower case letters only (e.g. `inventory`), used for the package, the URL prefix, the view folder and the
permission prefix. `<entity>` folder and URL segment: lowerCamelCase (`goods`, `purchaseOrder`).

## 2. Backend

**pom.xml** (exactly this shape; JeecgBoot 3.9 uses group id `org.jeecgframework.boot3`):

```xml
<?xml version="1.0" encoding="UTF-8"?>
<project xmlns="http://maven.apache.org/POM/4.0.0" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
         xsi:schemaLocation="http://maven.apache.org/POM/4.0.0 http://maven.apache.org/xsd/maven-4.0.0.xsd">
    <parent>
        <artifactId>jeecg-boot-module</artifactId>
        <groupId>org.jeecgframework.boot3</groupId>
        <version>3.9.6</version>
    </parent>
    <modelVersion>4.0.0</modelVersion>
    <artifactId>jeecg-module-<slug></artifactId>
    <dependencies>
        <dependency>
            <groupId>org.jeecgframework.boot3</groupId>
            <artifactId>jeecg-boot-base-core</artifactId>
        </dependency>
        <!-- only when the code uses org.jeecg.common.system.api (ISysBaseAPI: current user, dict text…) -->
        <dependency>
            <groupId>org.jeecgframework.boot3</groupId>
            <artifactId>jeecg-system-local-api</artifactId>
        </dependency>
    </dependencies>
</project>
```
No `<version>` on these dependencies, no extra plugins, no other dependencies unless the code really needs them.

**Platform facts:** Spring Boot 4, Java 17, `jakarta.*` (never `javax.servlet`), MyBatis-Plus 3.5, Shiro + JWT,
springdoc/Knife4j (`io.swagger.v3.oas.annotations.*`: `@Tag`, `@Operation`, `@Schema`), Lombok, FastJSON 2, AutoPoi.

**Entity:** `@Data @EqualsAndHashCode(callSuper = false) @Accessors(chain = true) @TableName("<table>") @Schema(description=…)`,
`implements Serializable`, `@TableId(type = IdType.ASSIGN_ID) private String id;`, plus `createBy`, `createTime`,
`updateBy`, `updateTime`, `sysOrgCode` (JeecgBoot fills them). Dates: `@JsonFormat(timezone = "GMT+8", pattern = "yyyy-MM-dd HH:mm:ss")`
+ `@DateTimeFormat(pattern = "yyyy-MM-dd HH:mm:ss")` (or `yyyy-MM-dd`). Money: `java.math.BigDecimal`. Excel columns:
`@Excel(name = "…", width = 15)` (`dicCode = "…"` for dictionary fields). Dictionary text in lists: `@Dict(dicCode = "<code>")`
(`org.jeecg.common.aspect.annotation.Dict`). Table and column names snake_case; fields camelCase.

**Mapper:** `public interface <E>Mapper extends BaseMapper<<E>>` (+ `mapper/xml/<E>Mapper.xml` with the namespace, even if empty).
**Service:** `I<E>Service extends IService<<E>>`, `<E>ServiceImpl extends ServiceImpl<<E>Mapper, <E>> implements I<E>Service`, `@Service`.

**Controller** (as the code generator writes it):
```java
@Tag(name = "<中文名>")
@RestController
@RequestMapping("/<slug>/<entity>")
@Slf4j
public class <E>Controller extends JeecgController<<E>, I<E>Service> {
    @Autowired private I<E>Service <e>Service;

    @Operation(summary = "<中文名>-分页列表查询")
    @GetMapping("/list")
    public Result<IPage<<E>>> queryPageList(<E> <e>, @RequestParam(name = "pageNo", defaultValue = "1") Integer pageNo,
            @RequestParam(name = "pageSize", defaultValue = "10") Integer pageSize, HttpServletRequest req) {
        QueryWrapper<<E>> queryWrapper = QueryGenerator.initQueryWrapper(<e>, req.getParameterMap());
        return Result.OK(<e>Service.page(new Page<>(pageNo, pageSize), queryWrapper));
    }
    @AutoLog(value = "<中文名>-添加") @Operation(summary = "<中文名>-添加")
    @RequiresPermissions("<slug>:<table>:add") @PostMapping("/add")            public Result<String> add(@RequestBody <E> e) {…}
    @RequiresPermissions("<slug>:<table>:edit") @RequestMapping(value = "/edit", method = {RequestMethod.PUT, RequestMethod.POST}) …
    @RequiresPermissions("<slug>:<table>:delete") @DeleteMapping("/delete")    … @RequestParam(name = "id") String id
    @RequiresPermissions("<slug>:<table>:deleteBatch") @DeleteMapping("/deleteBatch") … @RequestParam(name = "ids") String ids
    @GetMapping("/queryById") …
    @RequiresPermissions("<slug>:<table>:exportXls") @RequestMapping("/exportXls")
    public ModelAndView exportXls(HttpServletRequest request, <E> e) { return super.exportXls(request, e, <E>.class, "<中文名>"); }
    @RequiresPermissions("<slug>:<table>:importExcel") @RequestMapping(value = "/importExcel", method = RequestMethod.POST)
    public Result<?> importExcel(HttpServletRequest request, HttpServletResponse response) { return super.importExcel(request, response, <E>.class); }
}
```
- `GET /<slug>/<entity>/list` with no parameters must return `Result.OK` on an **empty** table — the factory calls it.
- The factory also calls every other `@GetMapping` (reports, alerts, details) with made-up values: a clear message is fine, an SQL
  error is not. Table names in `@Select` and XML must be the ones the SQL file creates; a report on an empty month returns zeros.
- **Large tables, by default:** the "Queries written for large tables" rules of `CLAUDE.md` hold here too. In `/list`:
  `pageSize = Math.min(pageSize, 100)`; when the entity has large columns (`text`, `longtext`, rich text, JSON), leave them out:
  `queryWrapper.select(<E>.class, f -> !Set.of("content", "remark_html").contains(f.getColumn()));` — `/queryById` returns them.
  Hand-written `@Select` / XML names its columns (no `SELECT *` for many rows), uses the module's real table names, and a page
  query takes `Page<…>` as its first parameter. No mapper or service call inside a loop over the page's rows: one `IN (…)`.
  Pickers of customers / products query the server by keyword with a page size, they do not load the whole table. The SQL file
  creates composite indexes for the list filters, the sort and the report's date column.
- Business actions (提交 / 审批 / 驳回 / 出入库…) are their own endpoints with their own permission codes, done in a
  `@Transactional` service method; errors via `throw new JeecgBootException("中文提示")` or `Result.error("中文提示")`.
- Current user: `LoginUser u = (LoginUser) SecurityUtils.getSubject().getPrincipal();` (`org.jeecg.common.system.vo.LoginUser`).

## 3. Frontend (jeecgboot-vue3)

Copy the code generator's vue3 set (section 0). Essentials:
- `<E>.api.ts`: `import { defHttp } from '/@/utils/http/axios';` an `enum Api` with `/<slug>/<entity>/list|add|edit|delete|deleteBatch|importExcel|exportXls`;
  export `list`, `deleteOne`, `batchDelete`, `saveOrUpdate`, `getExportUrl`, `getImportUrl` exactly as the template.
- `<E>.data.ts`: `import { BasicColumn, FormSchema } from '/@/components/Table';` export `columns: BasicColumn[]`,
  `searchFormSchema: FormSchema[]`, `formSchema: FormSchema[]` (`{ label, field, component: 'Input' | 'InputNumber' | 'DatePicker' | 'JDictSelectTag' | …, componentProps, dynamicRules }`; dictionary fields `component: 'JDictSelectTag', componentProps: { dictCode: '<code>' }` and list column `dataIndex: '<field>_dictText'`).
- `<E>List.vue`: `<script lang="ts" name="<slug>-<entity>" setup>`, `BasicTable` + `useListPage` + `TableAction`, toolbar buttons
  with `v-auth="'<slug>:<table>:add'"` etc. — the same codes as `@RequiresPermissions` and the SQL.
- `components/<E>Modal.vue`: `BasicModal` + `BasicForm` with `useModalInner`, calling `saveOrUpdate`.
- Only components and hooks that exist in `../jeecgboot-ref/jeecgboot-vue3/src` (`/@/components/Table`, `/@/components/Modal`,
  `/@/components/Form`, `/@/hooks/system/useListPage`, `/@/hooks/web/useMessage`, `JDictSelectTag`, `JVxeTable`…).
- Charts / dashboards: the official chart components under `/@/components/chart/` (see `views/dashboard/`).
- Finished, not generated-looking: amounts right-aligned with thousands separators and two decimals (`customRender`), a fixed
  `width` on every column, status fields as colored `a-tag`s, at most 2 actions in a row and the rest in `dropDownActions`
  (the action column never wraps), number + unit on the dashboard's cards, a legend with names and shares on a donut.

### The online demo (`uniapp/`) shows this same system

Users judge the system by the online preview, then run the JeecgBoot project: what they saw there is what they must get.
Write the Vue3 pages first, then the demo from them. On wide screens (H5, ≥ 992px):
- **Shell:** JeecgBoot's own: side menu 210px, `#001529`, white-ish text, the current item filled `#1890ff`; the top menu row is the
  system name with its icon and the sub-menus under it, opened; header bar 60px `#018ffb` with white text and the user at the right; a
  row of page tabs under it; page background `#f0f2f5`, white blocks, radius 2–4px, no large shadows or gradients. Use
  `biz-classic.uni.css` and override its variables for this (`--primary`, `--primary-fill`, `--link`: `#1890ff`; `--side-bg`:
  `#001529`; `--side-on-bg`: `#1890ff`). No theme picker.
- **Pages:** the same menus with the same names in the same order as `03_<slug>_menu.sql`; per list the same search fields, toolbar
  buttons, columns (names and order), status texts and tag colors, row actions and form fields as `<E>.data.ts` / `<E>List.vue`.
- **Dashboard:** the same cards, the same charts of the same type, in the same places on both sides. A nice idea for one side goes
  into both, or into neither.
- **Data:** the demo's sample rows are the rows of `04_<slug>_demo_data.sql` (same numbers, names, amounts), so the totals agree too.
On a phone the demo may turn tables into cards; names, fields and data stay the same. A revision that changes a page changes both.

## 4. Menu and permission SQL (the part that breaks the whole admin UI when wrong)

Use the exact column list of the official template. Ids: 32 characters max, unique, stable (e.g. `<slug>_menu_root`,
`<slug>_menu_goods`, `<slug>_btn_goods_add`). Make every script re-runnable: `DELETE FROM … WHERE id IN (…)` first.

```sql
-- top menu (folder): parent_id NULL, menu_type 0, url REQUIRED, component layouts/default/index, redirect = first page
INSERT INTO sys_permission(id, parent_id, name, url, component, component_name, redirect, menu_type, perms, perms_type, sort_no, always_show, icon, is_route, is_leaf, keep_alive, hidden, hide_tab, description, status, del_flag, rule_flag, create_by, create_time, update_by, update_time, internal_or_external)
VALUES ('<slug>_menu_root', NULL, '进销存', '/<slug>', 'layouts/default/index', NULL, '/<slug>/goods', 0, NULL, '1', 10.00, 0, 'ant-design:shop-outlined', 1, 0, 0, 0, 0, NULL, '1', 0, 0, 'admin', NOW(), NULL, NULL, 0);
-- a page: menu_type 1, parent = the folder, url = route, component = view path under src/views WITHOUT .vue
VALUES ('<slug>_menu_goods', '<slug>_menu_root', '商品管理', '/<slug>/goods', '<slug>/goods/GoodsList', NULL, NULL, 1, NULL, '1', 1.00, 0, NULL, 1, 0, 0, 0, 0, NULL, '1', 0, 0, 'admin', NOW(), NULL, NULL, 0);
-- a button permission: menu_type 2, parent = its page, url/component NULL, is_route 0, is_leaf 1, perms = the code
INSERT INTO sys_permission(id, parent_id, name, url, component, is_route, component_name, redirect, menu_type, perms, perms_type, sort_no, always_show, icon, is_leaf, keep_alive, hidden, hide_tab, description, create_by, create_time, update_by, update_time, del_flag, rule_flag, status, internal_or_external)
VALUES ('<slug>_btn_goods_add', '<slug>_menu_goods', '添加商品', NULL, NULL, 0, NULL, NULL, 2, '<slug>:<table>:add', '1', NULL, 0, NULL, 1, 0, 0, 0, NULL, 'admin', NOW(), NULL, NULL, 0, 0, '1', 0);
-- grant EVERY row above to the admin role (official admin role id), so admin sees the menu right away
-- use MD5(CONCAT(r.id, ':', p.id)) instead of REPLACE(UUID(), '-', ''): MySQL 8 may evaluate UUID() once across rows in INSERT...SELECT and fail with Duplicate entry
INSERT INTO sys_role_permission (id, role_id, permission_id)
SELECT MD5(CONCAT(r.id, ':', p.id)), r.id, p.id FROM sys_permission p JOIN sys_role r ON r.role_code = 'admin'
 WHERE p.id IN ('<slug>_menu_root', '<slug>_menu_goods', '<slug>_btn_goods_add' /* … every id */)
   AND NOT EXISTS (SELECT 1 FROM sys_role_permission x WHERE x.role_id = r.id AND x.permission_id = p.id);
```
Rules the factory checks:
- every top-level row (`parent_id` NULL) has a non-empty `url`; a NULL url breaks JeecgBoot's whole menu (blank screen);
- every page's `component` + `.vue` exists under `jeecgboot-vue3/src/views/`;
- every `@RequiresPermissions` code in the Java has a `menu_type` 2 row with that `perms`;
- every row is granted to the admin role;
- a page that has button rows below it: `is_leaf` 0; a button: `is_leaf` 1.
Extra business roles (采购员, 仓管…) are fine: add `sys_role` rows and grant them too, but admin always gets everything.

## 5. Dictionaries

```sql
INSERT INTO sys_dict (id, dict_name, dict_code, description, del_flag, create_by, create_time, update_by, update_time, type, tenant_id, low_app_id)
VALUES ('<slug>_dict_status', '单据状态', '<slug>_bill_status', NULL, 0, 'admin', NOW(), NULL, NULL, 0, 0, NULL);
INSERT INTO sys_dict_item (id, dict_id, item_text, item_value, item_color, description, sort_order, status, create_by, create_time, update_by, update_time)
VALUES ('<slug>_dict_status_1', '<slug>_dict_status', '草稿', '0', NULL, NULL, 1, 1, 'admin', NOW(), NULL, NULL);
```
`dict_code` is what `@Dict(dicCode=…)`, `@Excel(dicCode=…)` and `JDictSelectTag dictCode` use. Prefix codes with `<slug>_`.

## 6. Schema SQL

MySQL 8, `ENGINE=InnoDB DEFAULT CHARSET=utf8mb4`, `id varchar(32) NOT NULL PRIMARY KEY`, the standard columns
`create_by varchar(50)`, `create_time datetime`, `update_by varchar(50)`, `update_time datetime`, `sys_org_code varchar(64)`,
a `COMMENT` on the table and every column in the user's language, indexes on foreign keys and query fields, money
`decimal(18,2)`. `CREATE TABLE IF NOT EXISTS`. Table prefix `<slug>_` (e.g. `inventory_goods`) so nothing clashes with
JeecgBoot's own tables. No `CREATE DATABASE` / `USE` — the scripts run on the user's existing `jeecg-boot` database.

## 7. Before you finish

- `grep` that every `@RequiresPermissions("…")`, every `v-auth="'…'"` and every `perms` in `03_*_menu.sql` are the same set.
- Every page in the menu SQL has its `.vue`; every `.api.ts` URL has a controller mapping.
- Go through the menu once more: each page's demo has the same name, columns, buttons, cards and sample rows as its `.vue`.
- README / `docs/DEPLOYMENT.md`: copy `jeecg-module-<slug>` into `jeecg-boot/jeecg-boot-module/`, add
  `<module>jeecg-module-<slug></module>` to `jeecg-boot-module/pom.xml` and the dependency to
  `jeecg-module-system/jeecg-system-start/pom.xml`; copy `jeecgboot-vue3/src/views/<slug>` into the user's
  `jeecgboot-vue3/src/views/`; run the SQL files in name order; log in as admin.
