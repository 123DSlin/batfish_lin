package org.batfish.minesweeper.smt;

import static org.batfish.minesweeper.smt.Encoder.OUTPUT_DIRECTORY_PROPERTY;
import static org.hamcrest.MatcherAssert.assertThat;
import static org.hamcrest.Matchers.containsString;
import static org.hamcrest.Matchers.equalTo;
import static org.hamcrest.Matchers.greaterThan;
import static org.hamcrest.Matchers.instanceOf;

import com.google.common.collect.ImmutableSortedMap;
import com.google.devtools.build.runfiles.Runfiles;
import com.microsoft.z3.Context;
import com.microsoft.z3.Solver;
import com.microsoft.z3.Status;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.Set;
import org.batfish.common.Answerer;
import org.batfish.datamodel.IpWildcard;
import org.batfish.datamodel.answers.AnswerElement;
import org.batfish.main.Batfish;
import org.batfish.main.BatfishTestUtils;
import org.batfish.main.TestrigText;
import org.batfish.minesweeper.answers.SmtReachabilityAnswerElement;
import org.batfish.minesweeper.question.SmtReachabilityQuestionPlugin.ReachabilityQuestion;
import org.batfish.minesweeper.utils.ConfigLoader;
import org.junit.Rule;
import org.junit.Test;
import org.junit.rules.TemporaryFolder;

/** End-to-end regression test for IS-IS SPF and SR policy equations in the main SMT encoding. */
public final class IsisSrMainEncodingTest {

  @Rule public TemporaryFolder _temp = new TemporaryFolder();

  @Test
  public void testIsisAndSrArePartOfMainEncoding() throws Exception {
    Runfiles runfiles = Runfiles.create();
    String network = runfiles.rlocation("batfish/networks/tolerance_sr_te_demo_1_d_x");
    TestrigText testrig =
        TestrigText.builder()
            .setConfigurationBytes(
                ConfigLoader.loadAllFiles(Paths.get(network, "configs").toString(), ".cfg"))
            .build();
    Batfish batfish = BatfishTestUtils.getBatfishFromTestrigText(testrig, _temp);
    batfish.computeDataPlane(batfish.getSnapshot());

    Path output = _temp.newFolder("main-encoding").toPath();
    System.setProperty(OUTPUT_DIRECTORY_PROPERTY, output.toString());
    try {
      ReachabilityQuestion question = new ReachabilityQuestion();
      question.setIngressNodeRegex("s");
      question.setFinalNodeRegex("d");
      question.setDstIps(Set.of(IpWildcard.parse("5.5.5.5/32")));
      AnswerElement answer = Answerer.create(question, batfish).answer(batfish.getSnapshot());
      assertThat(answer, instanceOf(SmtReachabilityAnswerElement.class));
    } finally {
      System.clearProperty(OUTPUT_DIRECTORY_PROPERTY);
    }

    String smt =
        new String(Files.readAllBytes(output.resolve("smt_encoding.smt2")), StandardCharsets.UTF_8);
    assertThat(smt, containsString("Config_s_Interface_GigabitEthernet0_0_Isis_L2_cost"));
    assertThat(smt, containsString("ISIS-SPF_ISIS_L2_s_5_5_5_5_32_distance"));
    assertThat(smt, containsString("ISIS-SPF_ISIS_L2_s_5_5_5_5_32_ecmp_"));
    assertThat(
        smt, containsString("Config_s_SrPolicy_split_to_D_Path_explicit_upper_via_A_weight"));
    assertThat(
        smt, containsString("Config_s_SrPolicy_split_to_D_Path_explicit_upper_via_A_preference"));
    assertThat(smt, containsString("SR-POLICY_s_split_to_D_explicit_upper_via_A_available"));
    assertThat(smt, containsString("SR-POLICY_s_split_to_D_explicit_upper_via_A_selected"));
    assertThat(
        smt, containsString("SR-POLICY_s_split_to_D_explicit_upper_via_A_segment_0_forward_"));
    // Declaration + selection equation + use in the main CONTROL-FORWARDING equation.
    assertThat(
        occurrences(smt, "SR-POLICY_s_split_to_D_explicit_upper_via_A_selected"), greaterThan(2));
  }

  @Test
  public void testMultiHopNodeSidAndPreferenceAndTransitIsolation() throws Exception {
    // 4-node topology:
    //   s -- a -- d (direct a-d cost 100, so normal IP at a prefers a -> y -> d with cost 10+10=20)
    //   a -- y -- d (cost 10 each)
    // s has an SR policy to 5.5.5.5 (d's loopback, Node-SID 16005) with two candidates:
    //   - pref 200: explicit Node-SID 16005 (multi-hop s -> a -> y -> d via IGP!)
    //   - pref 100: explicit Adj-SIDs s->a (24001), a->d (24002)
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
            + " segment-list via-node-D\n"
            + "  index 10 mpls label 16005\n"
            + " segment-list via-adj-A-D\n"
            + "  index 10 mpls label 24001\n"
            + "  index 20 mpls label 24002\n"
            + " policy to-D\n"
            + "  color 100 end-point ipv4 5.5.5.5\n"
            + "  candidate-paths\n"
            + "   preference 200\n"
            + "    explicit segment-list via-node-D weight 50\n"
            + "   preference 100\n"
            + "    explicit segment-list via-adj-A-D weight 50\n!\n";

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
            + " isis metric 100\n"
            + " isis adjacency-sid absolute 24002\n!\n"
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
            + " global-block 16000 23999\n"
            + " local-block 24000 24999\n!\n";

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

    TestrigText testrig =
        TestrigText.builder()
            .setConfigurationBytes(
                ImmutableSortedMap.of(
                    "S.cfg", cfgS.getBytes(StandardCharsets.UTF_8),
                    "A.cfg", cfgA.getBytes(StandardCharsets.UTF_8),
                    "Y.cfg", cfgY.getBytes(StandardCharsets.UTF_8),
                    "D.cfg", cfgD.getBytes(StandardCharsets.UTF_8)))
            .build();
    Batfish batfish = BatfishTestUtils.getBatfishFromTestrigText(testrig, _temp);
    batfish.computeDataPlane(batfish.getSnapshot());

    Path output = _temp.newFolder("multihop-sr-encoding").toPath();
    System.setProperty(OUTPUT_DIRECTORY_PROPERTY, output.toString());
    try {
      ReachabilityQuestion question = new ReachabilityQuestion();
      question.setIngressNodeRegex("s");
      question.setFinalNodeRegex("d");
      question.setDstIps(Set.of(IpWildcard.parse("5.5.5.5/32")));
      AnswerElement answer = Answerer.create(question, batfish).answer(batfish.getSnapshot());
      assertThat(answer, instanceOf(SmtReachabilityAnswerElement.class));
    } finally {
      System.clearProperty(OUTPUT_DIRECTORY_PROPERTY);
    }

    String smt =
        new String(Files.readAllBytes(output.resolve("smt_encoding.smt2")), StandardCharsets.UTF_8);
    // 1. Multi-hop Node-SID emits transit on_path and forward equations for intermediate hops a and y.
    assertThat(smt, containsString("SR-POLICY_s_to_D_explicit_via_node_D_segment_0_on_path_a"));
    assertThat(smt, containsString("SR-POLICY_s_to_D_explicit_via_node_D_segment_0_on_path_y"));
    assertThat(
        smt,
        containsString("SR-POLICY_s_to_D_explicit_via_node_D_segment_0_forward_a_GigabitEthernet0_2"));
    assertThat(
        smt,
        containsString("SR-POLICY_s_to_D_explicit_via_node_D_segment_0_forward_y_GigabitEthernet0_1"));

    // 2. Verify with Z3 on the base SMT (stripping property negation check-sat):
    //    - Under original preferences (200 > 100), via-node-D is selected and transit y forwards.
    //    - When preferences are flipped (100 < 200), via-adj-A-D is selected, AND transit router a's
    //      normal IP forwarding (a -> y via Gi0/2) is STILL preserved (not suppressed by s's SR!).
    String baseSmt = stripTrailingPropertyAndCheckSat(smt);
    try (Context ctx = new Context()) {
      // Original preferences: via-node-D selected, via-adj-A-D not selected, y forwards for Node-SID.
      Solver s1 = ctx.mkSolver();
      s1.add(
          ctx.parseSMTLIB2String(
              baseSmt
                  + "\n(assert (not (and SR-POLICY_s_to_D_explicit_via_node_D_selected"
                  + " (not SR-POLICY_s_to_D_explicit_via_adj_A_D_selected)"
                  + " SR-POLICY_s_to_D_explicit_via_node_D_segment_0_forward_y_GigabitEthernet0_1)))",
              null,
              null,
              null,
              null));
      Status st1 = s1.check();
      assertThat("s1 model: " + (st1 == Status.SATISFIABLE ? s1.getModel() : ""), st1, equalTo(Status.UNSATISFIABLE));

      // Flipped preferences: via-adj-A-D selected, AND transit a still keeps its normal IP route
      // out GigabitEthernet0/2 (to y) in CONTROL-FORWARDING while also forwarding SR out Gi0/1!
      String flippedSmt =
          baseSmt
              .replace(
                  "(assert (= Config_s_SrPolicy_to_D_Path_explicit_via_node_D_preference 200))",
                  "(assert (= Config_s_SrPolicy_to_D_Path_explicit_via_node_D_preference 50))")
              .replace(
                  "(assert (= Config_s_SrPolicy_to_D_Path_explicit_via_adj_A_D_preference 100))",
                  "(assert (= Config_s_SrPolicy_to_D_Path_explicit_via_adj_A_D_preference 300))");
      Solver s2 = ctx.mkSolver();
      s2.add(
          ctx.parseSMTLIB2String(
              flippedSmt
                  + "\n(assert (not (and SR-POLICY_s_to_D_explicit_via_adj_A_D_selected"
                  + " (not SR-POLICY_s_to_D_explicit_via_node_D_selected)"
                  + " |0_CONTROL-FORWARDING_a_GigabitEthernet0/2|"
                  + " |0_CONTROL-FORWARDING_a_GigabitEthernet0/1|)))",
              null,
              null,
              null,
              null));
      assertThat(s2.check(), equalTo(Status.UNSATISFIABLE));
    }
  }

  private static String stripTrailingPropertyAndCheckSat(String smt) {
    StringBuilder out = new StringBuilder();
    for (String line : smt.split("\n")) {
      String trimmed = line.trim();
      if (trimmed.equals("(check-sat)")
          || trimmed.equals("(get-model)")
          || trimmed.equals(";(get-model)")
          || trimmed.contains("reachable_s")) {
        continue;
      }
      out.append(line).append('\n');
    }
    return out.toString();
  }

  private static int occurrences(String text, String value) {
    int count = 0;
    for (int offset = 0; (offset = text.indexOf(value, offset)) >= 0; offset += value.length()) {
      count++;
    }
    return count;
  }
}
