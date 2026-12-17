package org.batfish.minesweeper.smt;

import static org.batfish.minesweeper.smt.Encoder.OUTPUT_DIRECTORY_PROPERTY;
import static org.hamcrest.MatcherAssert.assertThat;
import static org.hamcrest.Matchers.equalTo;
import static org.hamcrest.Matchers.instanceOf;

import com.google.common.collect.ImmutableSortedMap;
import com.microsoft.z3.Context;
import com.microsoft.z3.Solver;
import com.microsoft.z3.Status;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Map;
import java.util.Set;
import org.batfish.common.Answerer;
import org.batfish.datamodel.IpWildcard;
import org.batfish.datamodel.answers.AnswerElement;
import org.batfish.main.Batfish;
import org.batfish.main.BatfishTestUtils;
import org.batfish.main.TestrigText;
import org.batfish.minesweeper.answers.SmtReachabilityAnswerElement;
import org.batfish.minesweeper.question.SmtReachabilityQuestionPlugin.ReachabilityQuestion;
import org.junit.Rule;
import org.junit.Test;
import org.junit.rules.TemporaryFolder;

/**
 * Independent Z3 verification framework for Phase 2 SR Policy SMT encoding correctness.
 *
 * <p>Covers SID resolution/binding, segment-list reachability, candidate availability, preference
 * selection, weighted multi-path shares, headend vs. transit forwarding equations, failure
 * failover, policy-failure IP fallback, and SR/IS-IS underlay coupling.
 */
public final class SrPolicySmtVerificationTest {

  @Rule public TemporaryFolder _temp = new TemporaryFolder();

  private String emitBaseSmt(
      String folderName,
      Map<String, String> configs,
      String ingress,
      String finalNode,
      String dstPrefix,
      int maxFailures)
      throws Exception {
    ImmutableSortedMap.Builder<String, byte[]> bytes = ImmutableSortedMap.naturalOrder();
    configs.forEach((name, content) -> bytes.put(name, content.getBytes(StandardCharsets.UTF_8)));
    TestrigText testrig = TestrigText.builder().setConfigurationBytes(bytes.build()).build();
    Batfish batfish = BatfishTestUtils.getBatfishFromTestrigText(testrig, _temp);
    batfish.computeDataPlane(batfish.getSnapshot());

    Path output = _temp.newFolder(folderName).toPath();
    System.setProperty(OUTPUT_DIRECTORY_PROPERTY, output.toString());
    try {
      ReachabilityQuestion question = new ReachabilityQuestion();
      question.setIngressNodeRegex(ingress);
      question.setFinalNodeRegex(finalNode);
      question.setDstIps(Set.of(IpWildcard.parse(dstPrefix)));
      question.setFailures(maxFailures);
      AnswerElement answer = Answerer.create(question, batfish).answer(batfish.getSnapshot());
      assertThat(answer, instanceOf(SmtReachabilityAnswerElement.class));
    } finally {
      System.clearProperty(OUTPUT_DIRECTORY_PROPERTY);
    }

    String raw =
        new String(Files.readAllBytes(output.resolve("smt_encoding.smt2")), StandardCharsets.UTF_8);
    StringBuilder base = new StringBuilder();
    for (String line : raw.split("\n")) {
      String trimmed = line.trim();
      if (trimmed.equals("(check-sat)")
          || trimmed.equals("(get-model)")
          || trimmed.equals(";(get-model)")
          || trimmed.contains("reachable_" + ingress)) {
        continue;
      }
      base.append(line).append('\n');
    }
    return base.toString();
  }

  private static void assertEntails(
      String label, String smt, String scenarioAssumptions, String expected) {
    try (Context ctx = new Context()) {
      String scenarioSmt = smt + "\n" + scenarioAssumptions + "\n";
      Solver satCheck = ctx.mkSolver();
      satCheck.add(ctx.parseSMTLIB2String(scenarioSmt, null, null, null, null));
      Status satStatus = satCheck.check();
      assertThat(
          label + " must be SAT under scenario assumptions", satStatus, equalTo(Status.SATISFIABLE));

      Solver entailCheck = ctx.mkSolver();
      entailCheck.add(
          ctx.parseSMTLIB2String(
              scenarioSmt + "(assert (not " + expected + "))\n", null, null, null, null));
      Status entailStatus = entailCheck.check();
      assertThat(
          label
              + " failed entailment; counterexample model:\n"
              + (entailStatus == Status.SATISFIABLE ? entailCheck.getModel() : ""),
          entailStatus,
          equalTo(Status.UNSATISFIABLE));
    }
  }

  private static Map<String, String> diamondSrTopology(
      int prefUpper, int weightUpper, int prefLower, int weightLower, int costSA, int costSB) {
    String cfgS =
        "hostname S\n!\n"
            + "interface GigabitEthernet0/0\n"
            + " ip address 10.0.1.1 255.255.255.252\n"
            + " ip router isis 1\n"
            + " isis network point-to-point\n"
            + " isis metric " + costSA + "\n"
            + " isis adjacency-sid absolute 24001\n!\n"
            + "interface GigabitEthernet0/1\n"
            + " ip address 10.0.2.1 255.255.255.252\n"
            + " ip router isis 1\n"
            + " isis network point-to-point\n"
            + " isis metric " + costSB + "\n"
            + " isis adjacency-sid absolute 24003\n!\n"
            + "router isis 1\n"
            + " net 49.0001.0000.0000.0001.00\n"
            + " is-type level-2-only\n"
            + " metric-style wide\n"
            + " segment-routing mpls\n!\n"
            + "segment-routing mpls\n"
            + " global-block 16000 23999\n"
            + " local-block 24000 24999\n!\n"
            + "segment-routing traffic-eng\n"
            + " segment-list upper\n"
            + "  index 10 mpls label 24001\n"
            + "  index 20 mpls label 24002\n"
            + " segment-list lower\n"
            + "  index 10 mpls label 24003\n"
            + "  index 20 mpls label 24004\n"
            + " policy split\n"
            + "  color 100 end-point ipv4 5.5.5.5\n"
            + "  candidate-paths\n"
            + "   preference " + prefUpper + "\n"
            + "    explicit segment-list upper weight " + weightUpper + "\n"
            + "   preference " + prefLower + "\n"
            + "    explicit segment-list lower weight " + weightLower + "\n!\n";
    String cfgA =
        "hostname A\n!\n"
            + "interface Loopback0\n"
            + " ip address 2.2.2.2 255.255.255.255\n"
            + " ip router isis 1\n"
            + " isis passive\n"
            + " isis prefix-sid absolute 16002\n!\n"
            + "interface GigabitEthernet0/0\n"
            + " ip address 10.0.1.2 255.255.255.252\n"
            + " ip router isis 1\n"
            + " isis network point-to-point\n"
            + " isis metric " + costSA + "\n!\n"
            + "interface GigabitEthernet0/1\n"
            + " ip address 10.0.3.1 255.255.255.252\n"
            + " ip router isis 1\n"
            + " isis network point-to-point\n"
            + " isis metric 10\n"
            + " isis adjacency-sid absolute 24002\n!\n"
            + "router isis 1\n"
            + " net 49.0001.0000.0000.0002.00\n"
            + " is-type level-2-only\n"
            + " metric-style wide\n"
            + " segment-routing mpls\n!\n"
            + "segment-routing mpls\n"
            + " global-block 16000 23999\n"
            + " local-block 24000 24999\n!\n";
    String cfgB =
        "hostname B\n!\n"
            + "interface GigabitEthernet0/0\n"
            + " ip address 10.0.2.2 255.255.255.252\n"
            + " ip router isis 1\n"
            + " isis network point-to-point\n"
            + " isis metric " + costSB + "\n!\n"
            + "interface GigabitEthernet0/1\n"
            + " ip address 10.0.4.1 255.255.255.252\n"
            + " ip router isis 1\n"
            + " isis network point-to-point\n"
            + " isis metric 10\n"
            + " isis adjacency-sid absolute 24004\n!\n"
            + "router isis 1\n"
            + " net 49.0001.0000.0000.0003.00\n"
            + " is-type level-2-only\n"
            + " metric-style wide\n"
            + " segment-routing mpls\n!\n"
            + "segment-routing mpls\n"
            + " global-block 16000 23999\n"
            + " local-block 24000 24999\n!\n";
    String cfgD =
        "hostname D\n!\n"
            + "interface Loopback0\n"
            + " ip address 5.5.5.5 255.255.255.255\n"
            + " ip router isis 1\n"
            + " isis passive\n"
            + " isis prefix-sid absolute 16005\n!\n"
            + "interface Loopback1\n"
            + " ip address 6.6.6.6 255.255.255.255\n"
            + " ip router isis 1\n"
            + " isis passive\n!\n"
            + "interface GigabitEthernet0/0\n"
            + " ip address 10.0.3.2 255.255.255.252\n"
            + " ip router isis 1\n"
            + " isis network point-to-point\n"
            + " isis metric 10\n!\n"
            + "interface GigabitEthernet0/1\n"
            + " ip address 10.0.4.2 255.255.255.252\n"
            + " ip router isis 1\n"
            + " isis network point-to-point\n"
            + " isis metric 10\n!\n"
            + "router isis 1\n"
            + " net 49.0001.0000.0000.0004.00\n"
            + " is-type level-2-only\n"
            + " metric-style wide\n"
            + " segment-routing mpls\n!\n"
            + "segment-routing mpls\n"
            + " global-block 16000 23999\n!\n";
    return Map.of("S.cfg", cfgS, "A.cfg", cfgA, "B.cfg", cfgB, "D.cfg", cfgD);
  }

  @Test
  public void testSidResolutionMixedStackAndInvalidLabelRejection() throws Exception {
    // s and a BOTH use local Adj-SID 24001 (local significance!); a also has global Node-SID 16002.
    // Policy tests:
    //   - local-reuse: [24001 (s->a), 24001 (a->d)] -> valid!
    //   - mixed-stack: [16002 (Node-SID a), 24001 (a->d)] -> valid!
    //   - unbound:     [29999] -> invalid (available = false)!
    String cfgS =
        "hostname S\n!\n"
            + "interface GigabitEthernet0/0\n"
            + " ip address 10.0.1.1 255.255.255.252\n"
            + " ip router isis 1\n"
            + " isis network point-to-point\n"
            + " isis metric 10\n"
            + " isis adjacency-sid absolute 24001\n!\n"
            + "router isis 1\n"
            + " net 49.0001.0000.0000.0001.00\n"
            + " is-type level-2-only\n"
            + " metric-style wide\n"
            + " segment-routing mpls\n!\n"
            + "segment-routing mpls\n"
            + " global-block 16000 23999\n"
            + " local-block 24000 24999\n!\n"
            + "segment-routing traffic-eng\n"
            + " segment-list local-reuse\n"
            + "  index 10 mpls label 24001\n"
            + "  index 20 mpls label 24001\n"
            + " segment-list mixed-stack\n"
            + "  index 10 mpls label 16002\n"
            + "  index 20 mpls label 24001\n"
            + " segment-list unbound\n"
            + "  index 10 mpls label 29999\n"
            + " policy p\n"
            + "  color 100 end-point ipv4 5.5.5.5\n"
            + "  candidate-paths\n"
            + "   preference 300\n"
            + "    explicit segment-list unbound weight 10\n"
            + "   preference 200\n"
            + "    explicit segment-list local-reuse weight 10\n"
            + "   preference 200\n"
            + "    explicit segment-list mixed-stack weight 10\n!\n";
    String cfgA =
        "hostname A\n!\n"
            + "interface Loopback0\n"
            + " ip address 2.2.2.2 255.255.255.255\n"
            + " ip router isis 1\n"
            + " isis passive\n"
            + " isis prefix-sid absolute 16002\n!\n"
            + "interface GigabitEthernet0/0\n"
            + " ip address 10.0.1.2 255.255.255.252\n"
            + " ip router isis 1\n"
            + " isis network point-to-point\n"
            + " isis metric 10\n!\n"
            + "interface GigabitEthernet0/1\n"
            + " ip address 10.0.2.1 255.255.255.252\n"
            + " ip router isis 1\n"
            + " isis network point-to-point\n"
            + " isis metric 10\n"
            + " isis adjacency-sid absolute 24001\n!\n"
            + "router isis 1\n"
            + " net 49.0001.0000.0000.0002.00\n"
            + " is-type level-2-only\n"
            + " metric-style wide\n"
            + " segment-routing mpls\n!\n"
            + "segment-routing mpls\n"
            + " global-block 16000 23999\n"
            + " local-block 24000 24999\n!\n";
    String cfgD =
        "hostname D\n!\n"
            + "interface Loopback0\n"
            + " ip address 5.5.5.5 255.255.255.255\n"
            + " ip router isis 1\n"
            + " isis passive\n!\n"
            + "interface GigabitEthernet0/0\n"
            + " ip address 10.0.2.2 255.255.255.252\n"
            + " ip router isis 1\n"
            + " isis network point-to-point\n"
            + " isis metric 10\n!\n"
            + "router isis 1\n"
            + " net 49.0001.0000.0000.0003.00\n"
            + " is-type level-2-only\n"
            + " metric-style wide\n"
            + " segment-routing mpls\n!\n"
            + "segment-routing mpls\n"
            + " global-block 16000 23999\n!\n";

    String base =
        emitBaseSmt(
            "sr-sid-resolve",
            Map.of("S.cfg", cfgS, "A.cfg", cfgA, "D.cfg", cfgD),
            "s",
            "d",
            "5.5.5.5/32",
            0);
    assertEntails(
        "Unbound SID is rejected; local Adj-SID reuse and mixed Node+Adj stack are both selected",
        base,
        "",
        "(and (not SR-POLICY_s_p_explicit_unbound_available)"
            + " (not SR-POLICY_s_p_explicit_unbound_selected)"
            + " SR-POLICY_s_p_explicit_local_reuse_available"
            + " SR-POLICY_s_p_explicit_local_reuse_selected"
            + " SR-POLICY_s_p_explicit_mixed_stack_available"
            + " SR-POLICY_s_p_explicit_mixed_stack_selected"
            + " (= SR-POLICY_s_p_explicit_local_reuse_share 0.5)"
            + " (= SR-POLICY_s_p_explicit_mixed_stack_share 0.5))");
  }

  @Test
  public void testEndpointMatchingAndCandidateAvailability() throws Exception {
    // Destination 6.6.6.6/32 does not match SR policy endpoint 5.5.5.5 -> SR policy inactive.
    String base =
        emitBaseSmt(
            "sr-endpoint-mismatch",
            diamondSrTopology(100, 80, 100, 20, 100, 10),
            "s",
            "d",
            "6.6.6.6/32",
            0);
    assertEntails(
        "Non-matching destination leaves SR candidates unavailable and uses normal IGP (s->b)",
        base,
        "",
        "(and (not SR-POLICY_s_split_explicit_upper_available)"
            + " (not SR-POLICY_s_split_explicit_lower_available)"
            + " (= SR-POLICY_s_split_total_weight 0)"
            + " (= SR-POLICY_s_split_explicit_upper_share 0.0)"
            + " (not |0_CONTROL-FORWARDING_s_GigabitEthernet0/0|)"
            + " |0_CONTROL-FORWARDING_s_GigabitEthernet0/1|)");
  }

  @Test
  public void testMultiPathWeightsPreferenceAndHeadendOverride() throws Exception {
    // IGP prefers s->b (cost 10 < 100), but SR policy on s has upper (pref 200, w=80) and lower (pref 100, w=20).
    String base =
        emitBaseSmt(
            "sr-pref-weight",
            diamondSrTopology(200, 80, 100, 20, 100, 10),
            "s",
            "d",
            "5.5.5.5/32",
            0);

    // 1. Strict preference 200 > 100: upper selected exclusively (share 1.0), overriding IGP s->b!
    assertEntails(
        "Higher preference upper overrides cheaper IGP path s->b",
        base,
        "",
        "(and SR-POLICY_s_split_explicit_upper_selected"
            + " (not SR-POLICY_s_split_explicit_lower_selected)"
            + " (= SR-POLICY_s_split_total_weight 80)"
            + " (= SR-POLICY_s_split_explicit_upper_share 1.0)"
            + " (= SR-POLICY_s_split_explicit_lower_share 0.0)"
            + " |0_CONTROL-FORWARDING_s_GigabitEthernet0/0|"
            + " (not |0_CONTROL-FORWARDING_s_GigabitEthernet0/1|))");

    // 2. Equal preferences (both 100) + symbolic weight change (30 vs 70): exact W-ECMP shares 0.3 / 0.7!
    String unpinned =
        base.replace("(assert (= Config_s_SrPolicy_split_Path_explicit_upper_preference 200))", "")
            .replace("(assert (= Config_s_SrPolicy_split_Path_explicit_upper_weight 80))", "")
            .replace("(assert (= Config_s_SrPolicy_split_Path_explicit_lower_weight 20))", "");
    assertEntails(
        "Equal preferences select both candidates with exact symbolic weight shares 30/100 and 70/100",
        unpinned,
        "(assert (= Config_s_SrPolicy_split_Path_explicit_upper_preference 100))\n"
            + "(assert (= Config_s_SrPolicy_split_Path_explicit_upper_weight 30))\n"
            + "(assert (= Config_s_SrPolicy_split_Path_explicit_lower_weight 70))\n",
        "(and SR-POLICY_s_split_explicit_upper_selected"
            + " SR-POLICY_s_split_explicit_lower_selected"
            + " (= SR-POLICY_s_split_total_weight 100)"
            + " (= SR-POLICY_s_split_explicit_upper_share (/ 3.0 10.0))"
            + " (= SR-POLICY_s_split_explicit_lower_share (/ 7.0 10.0))"
            + " |0_CONTROL-FORWARDING_s_GigabitEthernet0/0|"
            + " |0_CONTROL-FORWARDING_s_GigabitEthernet0/1|)");
  }

  @Test
  public void testFailureFailoverAndWeightRenormalization() throws Exception {
    // Equal-preference W-ECMP (80/20) under k=1 link failure.
    String base =
        emitBaseSmt(
            "sr-failover-wecmp",
            diamondSrTopology(100, 80, 100, 20, 10, 10),
            "s",
            "d",
            "5.5.5.5/32",
            1);

    // When a-d fails, upper becomes unavailable and lower renormalizes from 0.2 to 1.0.
    assertEntails(
        "a-d failure drops upper and renormalizes lower share to 1.0",
        base,
        "(assert (= |0_FAILED-EDGE_a_d| 1))\n"
            + "(assert (= |0_FAILED-EDGE_a_s| 0))\n"
            + "(assert (= |0_FAILED-EDGE_b_s| 0))\n"
            + "(assert (= |0_FAILED-EDGE_b_d| 0))\n",
        "(and (not SR-POLICY_s_split_explicit_upper_available)"
            + " (not SR-POLICY_s_split_explicit_upper_selected)"
            + " SR-POLICY_s_split_explicit_lower_selected"
            + " (= SR-POLICY_s_split_total_weight 20)"
            + " (= SR-POLICY_s_split_explicit_upper_share 0.0)"
            + " (= SR-POLICY_s_split_explicit_lower_share 1.0)"
            + " (not |0_CONTROL-FORWARDING_s_GigabitEthernet0/0|)"
            + " |0_CONTROL-FORWARDING_s_GigabitEthernet0/1|)");
  }

  @Test
  public void testAllSrCandidatesFailedFallsBackToNormalIpForwarding() throws Exception {
    // s has ONLY one SR candidate (upper via a->d), while IS-IS also has backup path s->b->d.
    String cfgS =
        "hostname S\n!\n"
            + "interface GigabitEthernet0/0\n"
            + " ip address 10.0.1.1 255.255.255.252\n"
            + " ip router isis 1\n"
            + " isis network point-to-point\n"
            + " isis metric 10\n"
            + " isis adjacency-sid absolute 24001\n!\n"
            + "interface GigabitEthernet0/1\n"
            + " ip address 10.0.2.1 255.255.255.252\n"
            + " ip router isis 1\n"
            + " isis network point-to-point\n"
            + " isis metric 50\n!\n"
            + "router isis 1\n"
            + " net 49.0001.0000.0000.0001.00\n"
            + " is-type level-2-only\n"
            + " metric-style wide\n"
            + " segment-routing mpls\n!\n"
            + "segment-routing mpls\n"
            + " local-block 24000 24999\n!\n"
            + "segment-routing traffic-eng\n"
            + " segment-list upper\n"
            + "  index 10 mpls label 24001\n"
            + "  index 20 mpls label 24002\n"
            + " policy single-upper\n"
            + "  color 100 end-point ipv4 5.5.5.5\n"
            + "  candidate-paths\n"
            + "   preference 100\n"
            + "    explicit segment-list upper weight 50\n!\n";
    Map<String, String> diamond = diamondSrTopology(100, 50, 100, 50, 10, 50);
    Map<String, String> configs =
        Map.of("S.cfg", cfgS, "A.cfg", diamond.get("A.cfg"), "B.cfg", diamond.get("B.cfg"), "D.cfg", diamond.get("D.cfg"));

    String base = emitBaseSmt("sr-fallback-ip", configs, "s", "d", "5.5.5.5/32", 1);
    // When a-d fails, SR policy becomes completely inactive and s falls back to IS-IS s->b->d.
    assertEntails(
        "Complete SR policy failure falls back to IS-IS normal forwarding s->b",
        base,
        "(assert (= |0_FAILED-EDGE_a_d| 1))\n"
            + "(assert (= |0_FAILED-EDGE_a_s| 0))\n"
            + "(assert (= |0_FAILED-EDGE_b_s| 0))\n"
            + "(assert (= |0_FAILED-EDGE_b_d| 0))\n",
        "(and (not SR-POLICY_s_single_upper_explicit_upper_selected)"
            + " (= SR-POLICY_s_single_upper_total_weight 0)"
            + " (= SR-POLICY_s_single_upper_explicit_upper_share 0.0)"
            + " (not |0_CONTROL-FORWARDING_s_GigabitEthernet0/0|)"
            + " |0_CONTROL-FORWARDING_s_GigabitEthernet0/1|)");
  }

  @Test
  public void testSrNodeSidFollowsIsisCostChangeAndUnderlayFailure() throws Exception {
    // s --10-- a --100-- d
    //          a --10-- y --10-- d
    // s has an SR policy with Node-SID 16005 (d).
    String cfgS =
        "hostname S\n!\n"
            + "interface GigabitEthernet0/0\n"
            + " ip address 10.0.1.1 255.255.255.252\n"
            + " ip router isis 1\n"
            + " isis network point-to-point\n"
            + " isis metric 10\n!\n"
            + "router isis 1\n"
            + " net 49.0001.0000.0000.0001.00\n"
            + " is-type level-2-only\n"
            + " metric-style wide\n"
            + " segment-routing mpls\n!\n"
            + "segment-routing mpls\n"
            + " global-block 16000 23999\n!\n"
            + "segment-routing traffic-eng\n"
            + " segment-list node-d\n"
            + "  index 10 mpls label 16005\n"
            + " policy to-d\n"
            + "  color 100 end-point ipv4 5.5.5.5\n"
            + "  candidate-paths\n"
            + "   preference 100\n"
            + "    explicit segment-list node-d weight 10\n!\n";
    String cfgA =
        "hostname A\n!\n"
            + "interface GigabitEthernet0/0\n"
            + " ip address 10.0.1.2 255.255.255.252\n"
            + " ip router isis 1\n"
            + " isis network point-to-point\n"
            + " isis metric 10\n!\n"
            + "interface GigabitEthernet0/1\n"
            + " ip address 10.0.2.1 255.255.255.252\n"
            + " ip router isis 1\n"
            + " isis network point-to-point\n"
            + " isis metric 100\n!\n"
            + "interface GigabitEthernet0/2\n"
            + " ip address 10.0.3.1 255.255.255.252\n"
            + " ip router isis 1\n"
            + " isis network point-to-point\n"
            + " isis metric 10\n!\n"
            + "router isis 1\n"
            + " net 49.0001.0000.0000.0002.00\n"
            + " is-type level-2-only\n"
            + " metric-style wide\n"
            + " segment-routing mpls\n!\n"
            + "segment-routing mpls\n"
            + " global-block 16000 23999\n!\n";
    String cfgY =
        "hostname Y\n!\n"
            + "interface GigabitEthernet0/0\n"
            + " ip address 10.0.3.2 255.255.255.252\n"
            + " ip router isis 1\n"
            + " isis network point-to-point\n"
            + " isis metric 10\n!\n"
            + "interface GigabitEthernet0/1\n"
            + " ip address 10.0.4.1 255.255.255.252\n"
            + " ip router isis 1\n"
            + " isis network point-to-point\n"
            + " isis metric 10\n!\n"
            + "router isis 1\n"
            + " net 49.0001.0000.0000.0003.00\n"
            + " is-type level-2-only\n"
            + " metric-style wide\n"
            + " segment-routing mpls\n!\n"
            + "segment-routing mpls\n"
            + " global-block 16000 23999\n!\n";
    String cfgD =
        "hostname D\n!\n"
            + "interface Loopback0\n"
            + " ip address 5.5.5.5 255.255.255.255\n"
            + " ip router isis 1\n"
            + " isis passive\n"
            + " isis prefix-sid absolute 16005\n!\n"
            + "interface GigabitEthernet0/0\n"
            + " ip address 10.0.2.2 255.255.255.252\n"
            + " ip router isis 1\n"
            + " isis network point-to-point\n"
            + " isis metric 100\n!\n"
            + "interface GigabitEthernet0/1\n"
            + " ip address 10.0.4.2 255.255.255.252\n"
            + " ip router isis 1\n"
            + " isis network point-to-point\n"
            + " isis metric 10\n!\n"
            + "router isis 1\n"
            + " net 49.0001.0000.0000.0004.00\n"
            + " is-type level-2-only\n"
            + " metric-style wide\n"
            + " segment-routing mpls\n!\n"
            + "segment-routing mpls\n"
            + " global-block 16000 23999\n!\n";

    String base =
        emitBaseSmt(
            "sr-isis-dep",
            Map.of("S.cfg", cfgS, "A.cfg", cfgA, "Y.cfg", cfgY, "D.cfg", cfgD),
            "s",
            "d",
            "5.5.5.5/32",
            1);

    // 1. Lowering IS-IS cost of a->d from 100 to 5 shifts Node-SID transit from a->y->d to a->d.
    String costUnpinned =
        base.replace("(assert (= Config_a_Interface_GigabitEthernet0_1_Isis_L2_cost 100))", "");
    assertEntails(
        "Lowering IS-IS cost of a->d to 5 shifts SR Node-SID transit directly to a->d",
        costUnpinned,
        "(assert (= Config_a_Interface_GigabitEthernet0_1_Isis_L2_cost 5))\n"
            + "(assert (= |0_FAILED-EDGE_a_s| 0))\n"
            + "(assert (= |0_FAILED-EDGE_a_d| 0))\n"
            + "(assert (= |0_FAILED-EDGE_a_y| 0))\n"
            + "(assert (= |0_FAILED-EDGE_d_y| 0))\n",
        "(and SR-POLICY_s_to_d_explicit_node_d_selected"
            + " SR-POLICY_s_to_d_explicit_node_d_segment_0_forward_a_GigabitEthernet0_1"
            + " (not SR-POLICY_s_to_d_explicit_node_d_segment_0_forward_a_GigabitEthernet0_2)"
            + " (not SR-POLICY_s_to_d_explicit_node_d_segment_0_on_path_y))");

    // 2. Failing underlay link y-d causes SR Node-SID to remain available and reroute over a->d.
    assertEntails(
        "Underlay link y-d failure reroutes SR Node-SID over a->d",
        base,
        "(assert (= |0_FAILED-EDGE_a_s| 0))\n"
            + "(assert (= |0_FAILED-EDGE_a_d| 0))\n"
            + "(assert (= |0_FAILED-EDGE_a_y| 0))\n"
            + "(assert (= |0_FAILED-EDGE_d_y| 1))\n",
        "(and SR-POLICY_s_to_d_explicit_node_d_available"
            + " SR-POLICY_s_to_d_explicit_node_d_selected"
            + " SR-POLICY_s_to_d_explicit_node_d_segment_0_forward_a_GigabitEthernet0_1"
            + " (not SR-POLICY_s_to_d_explicit_node_d_segment_0_forward_a_GigabitEthernet0_2))");
  }
}
