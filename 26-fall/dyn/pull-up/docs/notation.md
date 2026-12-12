# 引体向上课程报告符号表

对应 [报告源码](../report.tex) 与 [报告 PDF](../report.pdf)。
粗斜体表示向量或矩阵。角度在动力学计算中用弧度，图表中也用度表示。

## 时间与计次

| 符号 | 含义 | 单位 |
| --- | --- | --- |
| $t$、$\Delta t$ | 时刻、时间间隔 | s |
| $N$、$k$ | 任务总次数、当前动作序号 | 无量纲 |
| $t_{k,\mathrm{start}}$ | 第 $k$ 次上拉开始，首次为零，此后为入底时刻 | s |
| $t_{k,\mathrm{top}}$ | 第 $k$ 次有效过杠，保持开始 | s |
| $t_{k,\mathrm{end}}$ | 第 $k$ 次保持结束，该次计数完成 | s |
| $T$ | 全程时长，等于 $t_{N,\mathrm{end}}$ | s |

上拉积分从 start 到 top，保持从 top 到 end，回落从本次 end 到下次 start。
后续每次的 3 s 时限从前一次 end 算起。末次保持结束后不再计分。

## 人体几何与惯性

杆号 $i,a=1,2,3,4$ 依次表示手及前臂、上臂、头颈及躯干、双腿。
$O$ 是握点，$A$ 是肘，$B$ 是肩，$C$ 是头端，$D$ 是髋，$E$ 是腿杆末端，
$G$ 是全身质心。四杆的定向依次为 $OA,AB,CD,DE$。

| 符号 | 含义 | 单位 |
| --- | --- | --- |
| $x,y$ | 以握点为原点的水平、竖直坐标，向右、向上为正 | m |
| $y_A,y_B,y_G$ | 肘高、肩高、全身质心高度 | m |
| $\dot y_B$ | 肩点速度的竖直分量 | m·s⁻¹ |
| $l_i,d$ | 杆长、肩点距头端的距离 $CB$ | m |
| $m,m_i,\mu_i$ | 总质量、杆质量、归一化前的体段质量占比 | kg、kg、% |
| $J_i$ | 杆绕质心的转动惯量 | kg·m² |
| $g,\boldsymbol g$ | 重力加速度大小及向量 | m·s⁻² |
| $\boldsymbol n_i,\boldsymbol e_i$ | 沿杆及逆时针转过直角的单位向量 | 无量纲 |
| $\boldsymbol H,H_{ai}$ | 体段质心位置的几何系数矩阵及元素 | m |
| $\boldsymbol r_a,\boldsymbol r_G$ | 杆质心、全身质心的位置向量 | m |
| $\dot{\boldsymbol r}_a$ | 杆质心速度 | m·s⁻¹ |
| $\ddot{\boldsymbol r}_a$ | 杆质心加速度 | m·s⁻² |
| $\boldsymbol r_{\mathrm{joint},j},\dot{\boldsymbol r}_{\mathrm{joint},j}$ | 关节位置、关节速度 | m、m·s⁻¹ |

关节下标 $j=1,2,3$ 依次对应肘、肩、髋，也写作 $e,s,h$。
$\boldsymbol r_{\mathrm{joint},j}$ 分别等于
$\boldsymbol r_A,\boldsymbol r_B,\boldsymbol r_D$。
速度取相应位置对时间的导数，固定握点的速度为零。

## 姿态与摆腿

| 符号 | 含义 | 单位 |
| --- | --- | --- |
| $q_i$ | 杆的绝对方向角，从水平向右逆时针量起 | rad |
| $\omega_i=\dot q_i$ | 杆的绝对角速度 | rad·s⁻¹ |
| $\dot\omega_i=\ddot q_i$ | 杆的绝对角加速度 | rad·s⁻² |
| $q_2-q_1$ | 肘屈曲角 | rad |
| $\pi+q_3-q_2$ | 上臂抬举角 | rad |
| $\varphi=q_3-q_4$ | 髋屈曲角 | rad |
| $q_i+\pi/2$ | 相对竖直向下的倾角 | rad |
| $\boldsymbol D$ | 把四杆角速度变换为三个关节相对角速度的差分矩阵 | 无量纲 |
| $\omega_{\mathrm{rel},j}=\omega_{j+1}-\omega_j$ | 关节有符号相对角速度 | rad·s⁻¹ |
| $s(t)=\lvert \omega_{\mathrm{rel},h}\rvert$ | 双腿相对躯干的摆动速度 | rad·s⁻¹ |
| $s_{\max},s_{\mathrm{rms}}$ | 摆腿速度的峰值、均方根 | rad·s⁻¹ |
| $s_0$ | 后续实验拟设的摆腿速度上限 | rad·s⁻¹ |

髋关节有 $\omega_{\mathrm{rel},h}=-\dot\varphi$。
计算功率用 $\omega_{\mathrm{rel},h}$，计算摆腿速度用其绝对值。

## 动力学与力矩负担

| 符号 | 含义 | 单位 |
| --- | --- | --- |
| $\boldsymbol M,M_{ij}$ | 质量矩阵及其元素 | kg·m² |
| $S_{ij}$ | 两个杆方向对应的平动惯性耦合系数 | kg·m² |
| $b_i$ | 计算势能的质量加权长度系数 | kg·m |
| $C_i,G_i$ | 运动方程左端的速度二次项、重力项 | N·m |
| $Q_i$ | 第 $i$ 个广义坐标对应的非保守广义力 | N·m |
| $\boldsymbol R_j$ | 关节对远端子系统的反力 | N |
| $\tau_{\mathrm{act},j}$ | 主动控制力矩，左右两侧合计 | N·m |
| $\beta_j,\boldsymbol B$ | 黏性阻尼系数及其对角矩阵 | N·m·s·rad⁻¹ |
| $\tau_{\mathrm{damp},j}=-\beta_j\omega_{\mathrm{rel},j}$ | 被动阻尼力矩 | N·m |
| $\tau_{\mathrm{net},j}=\tau_{\mathrm{act},j}+\tau_{\mathrm{damp},j}$ | 关节合力矩，以远端杆逆时针受矩为正 | N·m |
| $I_2$ | 全程主动关节力矩平方和的时间积分 | N²·m²·s |
| $\tau_{\mathrm{act},\mathrm{rms}}$ | 主动力矩矢量模长的均方根 | N·m |
| $\tau_{\mathrm{act},h,\mathrm{rms}}$ | 髋关节主动力矩的均方根 | N·m |
| $\tau_{\mathrm{act},\mathrm{rms}}^2=I_2/T$ | 全程平均的力矩平方和 | N²·m² |

以作用于远端杆的逆时针力矩为正。运动方程使用合力矩，
两种优化目标都只计主动力矩。阻尼力矩的功率为
$-\beta_j\omega_{\mathrm{rel},j}^2$，其相反数为耗散率。

## 功率、功与能量

| 符号 | 含义 | 单位 |
| --- | --- | --- |
| $K,U,E=K+U$ | 全身动能、重力势能、机械能 | J |
| $K_f,U_f$ | 全程结束时的动能、势能 | J |
| $E_a$ | 单杆机械能，$E_4$ 表示双腿机械能 | J |
| $L=K-U$ | 拉格朗日量 | J |
| $P_j=\tau_{\mathrm{act},j}\omega_{\mathrm{rel},j}$ | 关节主动功率，两侧主动力矩功率之和 | W |
| $P_{R,j}=\boldsymbol R_j^{\mathsf T}\dot{\boldsymbol r}_{\mathrm{joint},j}$ | 关节反力对远端的功率 | W |
| $P_j^{\mathrm{near}},P_j^{\mathrm{far}}$ | 合力矩在近端、远端的功率 | W |
| $W^+,W^-$ | 各关节分别积分后求和的主动正功、主动负功 | J |
| $W_h^+,W_h^-$ | 髋关节主动正功、主动负功 | J |
| $W_k^+$ | 第 $k$ 次上拉的全身主动正功，不含保持和回落 | J |
| $W_{R,h}$ | 髋反力对双腿做的功 | J |
| $E_{\mathrm{abs}}=-W^-$ | 主动力矩做负功时从系统移走的机械能，取非负值 | J |
| $E_{\mathrm d}$ | 各关节的黏性阻尼耗散 | J |

当主动力矩与关节相对转动方向相反时，$P_j<0$，关节起制动作用。
在所考察的时间段内，先对各关节的 $\max(-P_j,0)$ 积分，再求和得到
$E_{\mathrm{abs}}$。其他关节同时做的正功不抵消这部分负功。
阻尼耗散另计。模型不描述这部分被吸收的能量在体内如何转化。

## 单次正功下界（附录 C）

| 符号 | 含义 | 单位 |
| --- | --- | --- |
| $t_\ast=t_{1,\mathrm{top}}$ | 首次有效过杠时刻 | s |
| $\alpha$ | 过杠时上臂方向角 $q_2$ 的下界 | rad |
| $\gamma_e,\gamma_s$ | 从静止悬垂到过杠，肘、肩相对角位移绝对值的下界 | rad |
| $W^+_{\mathrm{lb}}$ | 由势能增量与阻尼耗散得到的正功理论下界 | J |
| $W^+_\ast$ | 全部可行单次动作的正功下确界 | J |
| $W^+_{\mathrm{obs}}$ | 已核验单次动作中最低的重放正功 | J |

## 容易混淆的符号

- $t$ 是时刻，$T$ 是全程时长。top 是上拉结束，end 是保持结束。
- $Q_i$ 只表示广义力。力矩强度用 $\tau_{\mathrm{act},\mathrm{rms}}^2$ 表示，
  时长分解中的平均值是两个方案各自的均方根平方再取算术平均。
- $W^+$ 和 $W^-$ 表示功。图表单位中的 W 是瓦特。
  附表的 W、T 分别标记正功方案和力矩方案。
- 图中 $E$ 是点名，式中 $E$ 是机械能。$B,D,G$ 是点名，
  粗体 $\boldsymbol B,\boldsymbol D,\boldsymbol G$ 依次表示阻尼矩阵、
  差分矩阵和重力项向量。实验设置 A 至 D 只是组别标签。
- $\boldsymbol q,\boldsymbol\omega,\boldsymbol\omega_{\mathrm{rel}},\boldsymbol\tau_{\mathrm{act}}$、
  $\boldsymbol\tau_{\mathrm{damp}},\boldsymbol\tau_{\mathrm{net}},\boldsymbol C,\boldsymbol Q$ 是由对应分量组成的向量。

## 差分与数值方法

- $\Delta X$ 表示同一轨迹某区间的终值减初值。
- $\delta X$ 表示同一任务下力矩方案减正功方案，横线表示两者的算术平均。
- $\nabla_k X$ 表示同一轨迹中第 $k$ 次上拉与首次上拉之差。
  下标 start、top 分别取上拉起点和终点的值。
- $\delta_{\mathrm v}$ 表示虚变分，$\delta_{ij}$ 是克罗内克符号。
- $\boldsymbol x$ 为由角度和角速度组成的状态，$f$ 为状态方程右端。
- 配点区间时长 $h$ 用 s 表示。$\xi$ 是区间内的归一化时间，
  $\xi_j$ 为配点，$L_r$ 为拉格朗日基函数，$\boldsymbol X_r$ 为节点状态。
  $\boldsymbol\tau_{\mathrm{act},0},\boldsymbol\tau_{\mathrm{act},1}$ 为区间两端的主动力矩向量。
- $p_\sigma(P)$ 为正功率的平滑近似，$P$ 和平滑参数 $\sigma$ 均用 W 表示。
- $\eta$ 为求解时收紧角度和角速度限制所用的裕量数值。

## Python 变量与文件字段

| 物理量 | Python 计算变量 | 已存轨迹字段 |
| --- | --- | --- |
| 绝对角、绝对角速度 | `q`、`omega` | `q`、`w` |
| 关节位置、速度 | `r_joint`、`r_dot_joint` | 从姿态和角速度计算 |
| 有符号相对角速度 | `omega_rel` | 体段分析中的 `relative_rad_s` |
| 主动力矩 | `tau_act` | 控制和重放中的 `u`，体段分析中的 `torque_Nm` |
| 阻尼力矩、合力矩 | `tau_damp`、`tau_net` | `pose.npz` 中的 `passive_Nm`、`net_Nm` |

`r_joint` 按图中的点名取值。其中 `.A`、`.B`、`.D` 分别是肘、肩、髋。
反力计算中 `r_dot_joint` 的列依次对应
握点、肘、肩、髋，首列为零。关节角速度和力矩数组仅含肘、肩、髋，
Python 索引从零开始。文件字段保持归档时的名称。

`Trajectory` 的 `q`、`omega`、`tau_act` 是各时刻的角度、角速度和主动力矩。
`omega_rel`、`tau_damp` 和 `tau_net` 由它们计算。配点变量 `tau_act_scaled`
是主动力矩除以各关节力矩上限的无量纲值，不能直接用于功率计算。
肩高和竖直速度分别由 `shoulder_height`、`shoulder_vertical_velocity` 给出。

任务初值 `q0`、`initial_tau_act` 在配置文件中仍写作 `theta0`、
`initial_moments`，以保持已发布任务的校验摘要不变。
